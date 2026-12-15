"""Privileged helper daemon (chumpyd) managing Xray TUN sessions, DNS, and cleanup."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .xray_stats import LogRing, query_xray_outbound_totals
from .zapret_engine import (
    ZAPRET_FWMARK,
    ZAPRET_QNUM,
    ZAPRET_TCP_PORTS,
    ZAPRET_UDP_PORTS,
    build_nfqws_args,
    bundled_zapret_assets_dir,
    resolve_nfqws_binary,
)

_TUN_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
ZAPRET_RT_TABLE = 221
ZAPRET_RULE_PRIO = 1000
_IGNORED_IP_ROUTE_FLAGS = frozenset({"linkdown", "dead", "pervasive"})
_IGNORED_IP_ROUTE_TYPES = frozenset({"unreachable", "prohibit", "blackhole", "throw"})


def _trusted_xray_candidates() -> list[Path]:
    candidates: list[Path] = []
    env_bin = os.environ.get("CHUMPY_XRAY_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    project_bin = Path(__file__).resolve().parent.parent.parent / "bin" / "xray"
    candidates.append(project_bin)
    which = shutil.which("xray")
    if which:
        candidates.append(Path(which))
    candidates.extend([Path("/usr/bin/xray"), Path("/usr/local/bin/xray")])
    return candidates


def resolve_xray_binary(explicit: str | None = None) -> Path:
    trusted = [c for c in _trusted_xray_candidates() if c.is_file() and os.access(c, os.X_OK)]
    if explicit:
        exp_path = Path(explicit)
        if not exp_path.is_file() or not os.access(exp_path, os.X_OK):
            raise ValueError("Requested xray binary does not exist or is not executable")
        exp_res = exp_path.resolve()
        if exp_res not in {c.resolve() for c in trusted}:
            raise ValueError("Untrusted xray binary path")
        return exp_path
    if trusted:
        return trusted[0]
    raise FileNotFoundError("Xray-core binary not found")


class TunSessionRunner:
    """Owns the active Xray process, captured logs, and Linux DNS configuration."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._nfqws_proc: subprocess.Popen | None = None
        self._cfg_file: Path | None = None
        self._xray_bin: Path | None = None
        self._api_port: int = 0
        self._tun_name: str | None = None
        self._dns_applied = False
        self._zapret_nft_applied = False
        self._zapret_ipt_rules: list[tuple[str, str, list[str]]] = []
        self._zapret_ip_rules: list[tuple[str, str]] = []
        self._zapret_runtime_dir: Path | None = None
        self._session_seq = 0
        self.logs = LogRing()
        self.last_error: str | None = None

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_zapret_running(self) -> bool:
        with self._lock:
            return self._nfqws_proc is not None and self._nfqws_proc.poll() is None

    def start(
        self,
        config_json: str,
        assets_dir: str,
        xray_bin_path: str | None = None,
        api_port: int = 0,
        tun_name: str | None = None,
        dns_servers: list[str] | None = None,
        zapret_compat: bool = False,
        zapret_strategy: str = "general_alt9",
        zapret_assets_dir: str | None = None,
        nfqws_bin_path: str | None = None,
    ) -> None:
        self.stop()
        if tun_name and not _TUN_NAME_RE.fullmatch(tun_name):
            raise ValueError(f"Invalid TUN interface name: {tun_name}")
        validated_dns: list[str] = []
        for s in dns_servers or []:
            ipaddress.ip_address(s)
            validated_dns.append(s)

        with self._lock:
            self._session_seq += 1
            seq = self._session_seq
            self.logs.clear()
            self.last_error = None
            xray_bin = resolve_xray_binary(xray_bin_path)
            self._xray_bin = xray_bin
            self._api_port = api_port
            self._tun_name = tun_name

            tf = tempfile.NamedTemporaryFile(
                "w", suffix=".json", prefix="chumpy-xray-", delete=False, encoding="utf-8"
            )
            tf.write(config_json)
            tf.close()
            self._cfg_file = Path(tf.name)
            os.chmod(self._cfg_file, 0o600)

            env = os.environ.copy()
            env["XRAY_LOCATION_ASSET"] = assets_dir

            self._proc = subprocess.Popen(
                [str(xray_bin), "run", "-c", str(self._cfg_file)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            proc = self._proc
            threading.Thread(
                target=self._drain_logs, args=(proc,), daemon=True
            ).start()

        # Wait briefly to verify Xray did not exit immediately on invalid config/permissions.
        deadline = time.monotonic() + 1.2
        while time.monotonic() < deadline:
            with self._lock:
                if self._session_seq != seq:
                    return
            rc = proc.poll()
            if rc is not None:
                err_tail = self.logs.text().splitlines()[-5:]
                msg = " | ".join(err_tail) if err_tail else f"Xray exited with code {rc}"
                self.stop()
                raise RuntimeError(msg)
            if tun_name and self._iface_exists(tun_name):
                break
            time.sleep(0.08)

        with self._lock:
            if self._session_seq != seq:
                return
        if tun_name and zapret_compat:
            queue_active = self._start_builtin_nfqws(
                nfqws_bin_path=nfqws_bin_path,
                assets_dir=zapret_assets_dir,
                strategy=zapret_strategy,
                seq=seq,
            )
            self._apply_zapret_bypass(tun_name, queue_active=queue_active, seq=seq)
        if tun_name and validated_dns:
            self._apply_dns(tun_name, validated_dns, seq=seq)

    def _drain_logs(self, proc: subprocess.Popen) -> None:
        if proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                self.logs.append(line)
        except Exception:
            pass

    @staticmethod
    def _iface_exists(name: str) -> bool:
        return Path(f"/sys/class/net/{name}").exists()

    def _apply_dns(self, tun_name: str, dns_servers: list[str], seq: int | None = None) -> None:
        if not shutil.which("resolvectl"):
            return
        # Wait briefly for interface to appear if Xray takes a moment.
        for _ in range(15):
            if seq is not None:
                with self._lock:
                    if self._session_seq != seq:
                        return
            if self._iface_exists(tun_name):
                break
            time.sleep(0.1)
        if not self._iface_exists(tun_name):
            return
        try:
            with self._lock:
                if seq is not None and self._session_seq != seq:
                    return
                subprocess.run(
                    ["resolvectl", "dns", tun_name, *dns_servers],
                    capture_output=True,
                    timeout=3.0,
                )
                subprocess.run(
                    ["resolvectl", "domain", tun_name, "~."],
                    capture_output=True,
                    timeout=3.0,
                )
                subprocess.run(
                    ["resolvectl", "dnsovertls", tun_name, "no"],
                    capture_output=True,
                    timeout=3.0,
                )
                self._dns_applied = True
        except Exception:
            pass

    def _revert_dns(self) -> None:
        if self._dns_applied and self._tun_name and shutil.which("resolvectl"):
            try:
                subprocess.run(
                    ["resolvectl", "revert", self._tun_name],
                    capture_output=True,
                    timeout=2.0,
                )
            except Exception:
                pass
        self._dns_applied = False

    def _prepare_runtime_zapret_assets(self, src_dir: Path) -> Path:
        """Stage Zapret lists/bins in a world-readable temp dir so nobody-dropped nfqws can read them."""
        runtime_dir = Path(tempfile.mkdtemp(prefix="chumpy-zapret-"))
        os.chmod(runtime_dir, 0o755)
        if src_dir.is_dir():
            for entry in src_dir.iterdir():
                if entry.is_file():
                    dst = runtime_dir / entry.name
                    shutil.copyfile(entry, dst)
                    os.chmod(dst, 0o644)
        self._zapret_runtime_dir = runtime_dir
        return runtime_dir

    def _cleanup_runtime_zapret_assets(self) -> None:
        runtime_dir = self._zapret_runtime_dir
        self._zapret_runtime_dir = None
        if runtime_dir is not None:
            shutil.rmtree(runtime_dir, ignore_errors=True)

    def _start_builtin_nfqws(
        self,
        *,
        nfqws_bin_path: str | None,
        assets_dir: str | None,
        strategy: str,
        seq: int,
    ) -> bool:
        """Start Chumpy's bundled bin/nfqws on isolated queue 221; returns True if running."""
        try:
            nfqws_bin = resolve_nfqws_binary(nfqws_bin_path)
        except Exception as exc:
            self.logs.append(f"[chumpyd] Built-in Zapret unavailable ({exc}); running mark-only compatibility")
            return False

        zapret_assets = Path(assets_dir) if assets_dir else bundled_zapret_assets_dir()
        with self._lock:
            if self._session_seq != seq:
                return False
            self._stop_builtin_nfqws()
            try:
                staged_assets = self._prepare_runtime_zapret_assets(zapret_assets)
                cmd = [
                    str(nfqws_bin),
                    *build_nfqws_args(staged_assets, strategy, qnum=ZAPRET_QNUM, fwmark=ZAPRET_FWMARK),
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
            except Exception as exc:
                self._cleanup_runtime_zapret_assets()
                self.logs.append(f"[chumpyd] Failed to launch built-in nfqws: {exc}")
                return False
            self._nfqws_proc = proc
            threading.Thread(target=self._drain_logs, args=(proc,), daemon=True).start()

        time.sleep(0.15)
        with self._lock:
            if self._session_seq != seq:
                return False
            if proc.poll() is not None:
                self.logs.append(f"[chumpyd] Built-in nfqws exited early with code {proc.returncode}")
                self._nfqws_proc = None
                self._cleanup_runtime_zapret_assets()
                return False
            self.logs.append(f"[chumpyd] Built-in Zapret (nfqws) started: strategy={strategy}, qnum={ZAPRET_QNUM}")
            return True

    def _stop_builtin_nfqws(self) -> None:
        with self._lock:
            proc = self._nfqws_proc
            self._nfqws_proc = None
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.5)
            self._cleanup_runtime_zapret_assets()

    def _install_zapret_policy_routing(self, tun_name: str) -> None:
        """Route fwmark 0x40000000 packets (nfqws raw packets & marked bypasses) via physical table 221."""
        ip_bin = shutil.which("ip")
        if not ip_bin:
            return
        self._clear_zapret_policy_routing()
        mark_masked = f"{hex(ZAPRET_FWMARK)}/{hex(ZAPRET_FWMARK)}"
        for family in ("-4", "-6"):
            try:
                res = subprocess.run(
                    [ip_bin, family, "route", "show", "table", "main"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                )
                if res.returncode != 0:
                    continue
            except Exception:
                continue

            added = 0
            for raw_line in (res.stdout or "").splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    tokens = shlex.split(line)
                except ValueError:
                    continue
                if not tokens or tokens[0] in _IGNORED_IP_ROUTE_TYPES:
                    continue
                if any(tokens[i] == "dev" and i + 1 < len(tokens) and tokens[i + 1] == tun_name for i in range(len(tokens))):
                    continue
                filtered = [t for t in tokens if t not in _IGNORED_IP_ROUTE_FLAGS]
                if not filtered:
                    continue
                try:
                    rep = subprocess.run(
                        [ip_bin, family, "route", "replace", *filtered, "table", str(ZAPRET_RT_TABLE)],
                        capture_output=True,
                        text=True,
                        timeout=3.0,
                    )
                    if rep.returncode == 0:
                        added += 1
                except Exception:
                    pass

            if added > 0:
                try:
                    rule_res = subprocess.run(
                        [
                            ip_bin,
                            family,
                            "rule",
                            "add",
                            "fwmark",
                            mark_masked,
                            "lookup",
                            str(ZAPRET_RT_TABLE),
                            "priority",
                            str(ZAPRET_RULE_PRIO),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=3.0,
                    )
                    if rule_res.returncode == 0:
                        self._zapret_ip_rules.append((family, mark_masked))
                    else:
                        err = (rule_res.stderr or "").strip()
                        self.logs.append(f"[chumpyd] Zapret policy rule ({family}) failed: {err}")
                except Exception as exc:
                    self.logs.append(f"[chumpyd] Zapret policy rule ({family}) error: {exc}")

    def _clear_zapret_policy_routing(self) -> None:
        ip_bin = shutil.which("ip")
        if not ip_bin:
            self._zapret_ip_rules = []
            return
        mark_masked = f"{hex(ZAPRET_FWMARK)}/{hex(ZAPRET_FWMARK)}"
        families = {fam for fam, _ in self._zapret_ip_rules} or {"-4", "-6"}
        for family in families:
            for _ in range(4):
                try:
                    res = subprocess.run(
                        [ip_bin, family, "rule", "del", "fwmark", mark_masked, "lookup", str(ZAPRET_RT_TABLE)],
                        capture_output=True,
                        text=True,
                        timeout=2.0,
                    )
                    if res.returncode != 0:
                        break
                except Exception:
                    break
            try:
                subprocess.run(
                    [ip_bin, family, "route", "flush", "table", str(ZAPRET_RT_TABLE)],
                    capture_output=True,
                    timeout=2.0,
                )
            except Exception:
                pass
        self._zapret_ip_rules = []

    def _apply_zapret_bypass(
        self, tun_name: str, *, queue_active: bool = False, seq: int | None = None
    ) -> None:
        """Install isolated nftables/iptables rules and policy table 221 for Zapret fwmark 0x40000000."""
        if not _TUN_NAME_RE.fullmatch(tun_name):
            return
        with self._lock:
            if seq is not None and self._session_seq != seq:
                return
            self._clear_zapret_bypass()
            self._install_zapret_policy_routing(tun_name)
            nft = shutil.which("nft")
            if nft:
                queue_chains = ""
                if queue_active:
                    queue_chains = (
                        "    chain post_queue {\n"
                        "        type filter hook postrouting priority -150; policy accept;\n"
                        f'        oifname != "lo" oifname != "{tun_name}" meta mark and {hex(ZAPRET_FWMARK)} == 0 tcp dport {{{ZAPRET_TCP_PORTS}}} ct original packets 1-6 queue num {ZAPRET_QNUM} bypass\n'
                        f'        oifname != "lo" oifname != "{tun_name}" meta mark and {hex(ZAPRET_FWMARK)} == 0 udp dport {{{ZAPRET_UDP_PORTS}}} ct original packets 1-6 queue num {ZAPRET_QNUM} bypass\n'
                        "    }\n"
                    )
                for expr in (
                    f'oifname "{tun_name}" meta mark set meta mark | {hex(ZAPRET_FWMARK)}',
                    f'oifname "{tun_name}" meta mark == 0 meta mark set {hex(ZAPRET_FWMARK)}',
                ):
                    script = (
                        "table inet chumpy_zapret {\n"
                        "    chain post_mark {\n"
                        "        type filter hook postrouting priority -160; policy accept;\n"
                        f"        {expr}\n"
                        "    }\n"
                        f"{queue_chains}"
                        "}\n"
                    )
                    try:
                        res = subprocess.run(
                            [nft, "-f", "-"],
                            input=script,
                            text=True,
                            capture_output=True,
                            timeout=3.0,
                        )
                        if res.returncode == 0:
                            self._zapret_nft_applied = True
                            return
                    except Exception:
                        pass

            # Fallback to iptables/ip6tables mangle table if nft is unavailable or failed.
            ipt_tcp = ZAPRET_TCP_PORTS.replace("-", ":")
            ipt_udp = ZAPRET_UDP_PORTS.replace("-", ":")
            mark_masked = f"{hex(ZAPRET_FWMARK)}/{hex(ZAPRET_FWMARK)}"
            for bin_name in ("iptables", "ip6tables"):
                cmd = shutil.which(bin_name)
                if not cmd:
                    continue
                loop_cidr = "::1/128" if bin_name == "ip6tables" else "127.0.0.0/8"
                specs: list[tuple[str, list[str]]] = [
                    ("POSTROUTING", ["-o", tun_name, "-j", "MARK", "--or-mark", hex(ZAPRET_FWMARK)])
                ]
                if queue_active:
                    specs.extend(
                        [
                            (
                                "POSTROUTING",
                                [
                                    "!", "-o", tun_name,
                                    "!", "-d", loop_cidr,
                                    "-p", "tcp", "-m", "multiport", "--dports", ipt_tcp,
                                    "-m", "connbytes", "--connbytes-dir=original", "--connbytes-mode=packets", "--connbytes", "1:6",
                                    "-m", "mark", "!", "--mark", mark_masked,
                                    "-j", "NFQUEUE", "--queue-num", str(ZAPRET_QNUM), "--queue-bypass",
                                ],
                            ),
                            (
                                "POSTROUTING",
                                [
                                    "!", "-o", tun_name,
                                    "!", "-d", loop_cidr,
                                    "-p", "udp", "-m", "multiport", "--dports", ipt_udp,
                                    "-m", "connbytes", "--connbytes-dir=original", "--connbytes-mode=packets", "--connbytes", "1:6",
                                    "-m", "mark", "!", "--mark", mark_masked,
                                    "-j", "NFQUEUE", "--queue-num", str(ZAPRET_QNUM), "--queue-bypass",
                                ],
                            ),
                        ]
                    )
                for chain, spec in specs:
                    try:
                        res = subprocess.run(
                            [cmd, "-t", "mangle", "-I", chain, "1", *spec],
                            capture_output=True,
                            timeout=3.0,
                        )
                        if res.returncode == 0:
                            self._zapret_ipt_rules.append((cmd, chain, spec))
                    except Exception:
                        pass

            if not self._zapret_ipt_rules:
                self.logs.append("[chumpyd] Zapret TUN bypass rule could not be installed (neither nft nor iptables succeeded)")

    def _clear_zapret_bypass(self) -> None:
        with self._lock:
            self._clear_zapret_policy_routing()
            nft = shutil.which("nft")
            if nft and self._zapret_nft_applied:
                try:
                    res = subprocess.run(
                        [nft, "delete", "table", "inet", "chumpy_zapret"],
                        capture_output=True,
                        text=True,
                        timeout=2.0,
                    )
                    err = (res.stderr or "").lower()
                    if res.returncode == 0 or "no such file" in err or "does not exist" in err:
                        self._zapret_nft_applied = False
                except Exception:
                    pass
            elif not nft:
                self._zapret_nft_applied = False

            remaining: list[tuple[str, str, list[str]]] = []
            for cmd, chain, spec in self._zapret_ipt_rules:
                cleared = False
                for _ in range(4):
                    try:
                        res = subprocess.run(
                            [cmd, "-t", "mangle", "-D", chain, *spec],
                            capture_output=True,
                            text=True,
                            timeout=2.0,
                        )
                        err = (res.stderr or "").lower()
                        if res.returncode != 0:
                            if "does not exist" in err or "no chain/target/match" in err or "bad rule" in err:
                                cleared = True
                            break
                        cleared = True
                    except Exception:
                        break
                if not cleared:
                    remaining.append((cmd, chain, spec))
            self._zapret_ipt_rules = remaining

    def stats(self) -> tuple[int, int] | None:
        with self._lock:
            if not self.is_running() or self._xray_bin is None or self._api_port <= 0:
                return None
            xray_bin = self._xray_bin
            api_port = self._api_port
        return query_xray_outbound_totals(xray_bin, api_port)

    def stop(self) -> None:
        with self._lock:
            self._session_seq += 1
            self._revert_dns()
            self._clear_zapret_bypass()
            self._stop_builtin_nfqws()
            proc = self._proc
            self._proc = None
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
            if self._cfg_file is not None:
                self._cfg_file.unlink(missing_ok=True)
                self._cfg_file = None


def serve_daemon(socket_path: Path, uid: int | None = None, oneshot: bool = False) -> int:
    runner = TunSessionRunner()
    # Clean up any leftover Zapret bypass table and policy routing from an abrupt SIGKILL daemon restart.
    runner._clear_zapret_policy_routing()
    nft = shutil.which("nft")
    if nft:
        try:
            subprocess.run([nft, "delete", "table", "inet", "chumpy_zapret"], capture_output=True, timeout=2.0)
        except Exception:
            pass
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.is_symlink() or socket_path.exists():
        socket_path.unlink(missing_ok=True)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(socket_path))
    if uid is not None:
        os.chown(socket_path, uid, -1)
        os.chmod(socket_path, 0o600)
    else:
        os.chmod(socket_path, 0o600 if os.geteuid() != 0 else 0o660)
    srv.listen(8)
    srv.settimeout(0.5)

    allowed_uids = {0, os.geteuid()}
    if uid is not None:
        allowed_uids.add(uid)

    stop_event = threading.Event()

    def _handle_sig(_signum, _frame):
        stop_event.set()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, _handle_sig)
        signal.signal(signal.SIGINT, _handle_sig)

    def _handle_client(conn: socket.socket) -> None:
        try:
            conn.settimeout(5.0)
            if hasattr(socket, "SO_PEERCRED"):
                creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
                _, peer_uid, _ = struct.unpack("3i", creds)
                if peer_uid not in allowed_uids:
                    raise PermissionError("Unauthorized daemon client UID")
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
                if len(data) > 4 * 1024 * 1024:
                    raise ValueError("Request too large")
            if not data:
                return
            req = json.loads(data.decode("utf-8"))
            cmd = req.get("cmd")
            if cmd == "ping":
                resp = {"ok": True}
            elif cmd == "start":
                runner.start(
                    config_json=req["config_json"],
                    assets_dir=req["assets_dir"],
                    xray_bin_path=req.get("xray_bin"),
                    api_port=int(req.get("api_port", 0)),
                    tun_name=req.get("tun_name"),
                    dns_servers=req.get("dns_servers"),
                    zapret_compat=bool(req.get("zapret_compat", False)),
                    zapret_strategy=str(req.get("zapret_strategy") or "general_alt9"),
                    zapret_assets_dir=req.get("zapret_assets_dir"),
                    nfqws_bin_path=req.get("nfqws_bin"),
                )
                resp = {"ok": True, "zapret_running": runner.is_zapret_running()}
            elif cmd == "stop":
                runner.stop()
                resp = {"ok": True}
                if oneshot:
                    stop_event.set()
            elif cmd == "status":
                resp = {
                    "ok": True,
                    "running": runner.is_running(),
                    "zapret_running": runner.is_zapret_running(),
                }
            elif cmd == "stats":
                st = runner.stats()
                resp = {
                    "ok": True,
                    "running": runner.is_running(),
                    "rx": st[0] if st else None,
                    "tx": st[1] if st else None,
                }
            elif cmd == "logs":
                resp = {"ok": True, "logs": runner.logs.text()}
            elif cmd == "shutdown":
                runner.stop()
                resp = {"ok": True}
                stop_event.set()
            else:
                resp = {"ok": False, "error": f"Unknown command: {cmd}"}
        except Exception as exc:
            resp = {"ok": False, "error": str(exc)}
        try:
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except Exception:
            pass
        finally:
            conn.close()

    try:
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=_handle_client, args=(conn,), daemon=True).start()
    finally:
        runner.stop()
        srv.close()
        socket_path.unlink(missing_ok=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Chumpy privileged TUN daemon")
    parser.add_argument("--socket", default="/run/chumpy/chumpyd.sock")
    parser.add_argument("--uid", type=int, default=None)
    parser.add_argument("--oneshot", action="store_true")
    args = parser.parse_args()
    return serve_daemon(Path(args.socket), uid=args.uid, oneshot=args.oneshot)


if __name__ == "__main__":
    sys.exit(main())
