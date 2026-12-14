"""Privileged helper daemon (chumpyd) managing Xray TUN sessions, DNS, and cleanup."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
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

_TUN_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")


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
        self._cfg_file: Path | None = None
        self._xray_bin: Path | None = None
        self._api_port: int = 0
        self._tun_name: str | None = None
        self._dns_applied = False
        self._zapret_nft_applied = False
        self._zapret_ipt_rules: set[tuple[str, str]] = set()
        self._session_seq = 0
        self.logs = LogRing()
        self.last_error: str | None = None

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(
        self,
        config_json: str,
        assets_dir: str,
        xray_bin_path: str | None = None,
        api_port: int = 0,
        tun_name: str | None = None,
        dns_servers: list[str] | None = None,
        zapret_compat: bool = False,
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
            self._apply_zapret_bypass(tun_name, seq=seq)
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

    def _apply_zapret_bypass(self, tun_name: str, seq: int | None = None) -> None:
        """Mark packets routed into the TUN device with Zapret fwmark 0x40000000 so nfqws ignores VPN traffic."""
        if not _TUN_NAME_RE.fullmatch(tun_name):
            return
        with self._lock:
            if seq is not None and self._session_seq != seq:
                return
            self._clear_zapret_bypass()
            nft = shutil.which("nft")
            if nft:
                for expr in (
                    f'oifname "{tun_name}" meta mark set meta mark | 0x40000000',
                    f'oifname "{tun_name}" meta mark == 0 meta mark set 0x40000000',
                ):
                    script = (
                        "table inet chumpy_zapret {\n"
                        "    chain post {\n"
                        "        type filter hook postrouting priority -160; policy accept;\n"
                        f"        {expr}\n"
                        "    }\n"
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
            for bin_name in ("iptables", "ip6tables"):
                cmd = shutil.which(bin_name)
                if not cmd:
                    continue
                try:
                    res = subprocess.run(
                        [cmd, "-t", "mangle", "-I", "POSTROUTING", "1", "-o", tun_name, "-j", "MARK", "--or-mark", "0x40000000"],
                        capture_output=True,
                        timeout=3.0,
                    )
                    if res.returncode == 0:
                        self._zapret_ipt_rules.add((cmd, tun_name))
                except Exception:
                    pass

            if not self._zapret_ipt_rules:
                self.logs.append("[chumpyd] Zapret TUN bypass rule could not be installed (neither nft nor iptables succeeded)")

    def _clear_zapret_bypass(self) -> None:
        with self._lock:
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

            for cmd, iface in list(self._zapret_ipt_rules):
                cleared = False
                for _ in range(4):
                    try:
                        res = subprocess.run(
                            [cmd, "-t", "mangle", "-D", "POSTROUTING", "-o", iface, "-j", "MARK", "--or-mark", "0x40000000"],
                            capture_output=True,
                            text=True,
                            timeout=2.0,
                        )
                        err = (res.stderr or "").lower()
                        if res.returncode != 0:
                            if "does not exist" in err or "no chain/target/match" in err or "bad rule" in err or not cleared:
                                cleared = True
                            break
                        cleared = True
                    except Exception:
                        break
                if cleared:
                    self._zapret_ipt_rules.discard((cmd, iface))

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
    # Clean up any leftover Zapret bypass table from an abrupt SIGKILL daemon restart.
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
                )
                resp = {"ok": True}
            elif cmd == "stop":
                runner.stop()
                resp = {"ok": True}
                if oneshot:
                    stop_event.set()
            elif cmd == "status":
                resp = {"ok": True, "running": runner.is_running()}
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
