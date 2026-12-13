"""Privileged helper daemon (chumpyd) managing Xray TUN sessions, DNS, and cleanup."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .xray_stats import LogRing, query_xray_outbound_totals


def resolve_xray_binary(explicit: str | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_bin = os.environ.get("CHUMPY_XRAY_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    project_bin = Path(__file__).resolve().parent.parent.parent / "bin" / "xray"
    candidates.append(project_bin)
    which = shutil.which("xray")
    if which:
        candidates.append(Path(which))
    candidates.extend([Path("/usr/bin/xray"), Path("/usr/local/bin/xray")])
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c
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
    ) -> None:
        self.stop()
        with self._lock:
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
            rc = proc.poll()
            if rc is not None:
                err_tail = self.logs.text().splitlines()[-5:]
                msg = " | ".join(err_tail) if err_tail else f"Xray exited with code {rc}"
                self.stop()
                raise RuntimeError(msg)
            if tun_name and self._iface_exists(tun_name):
                break
            time.sleep(0.08)

        if tun_name and dns_servers:
            self._apply_dns(tun_name, dns_servers)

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

    def _apply_dns(self, tun_name: str, dns_servers: list[str]) -> None:
        if not shutil.which("resolvectl"):
            return
        # Wait briefly for interface to appear if Xray takes a moment.
        for _ in range(15):
            if self._iface_exists(tun_name):
                break
            time.sleep(0.1)
        if not self._iface_exists(tun_name):
            return
        try:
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

    def stats(self) -> tuple[int, int] | None:
        with self._lock:
            if not self.is_running() or self._xray_bin is None or self._api_port <= 0:
                return None
            return query_xray_outbound_totals(self._xray_bin, self._api_port)

    def stop(self) -> None:
        with self._lock:
            self._revert_dns()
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
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    socket_path.unlink(missing_ok=True)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(socket_path))
    if uid is not None:
        os.chown(socket_path, uid, -1)
        os.chmod(socket_path, 0o600)
    else:
        os.chmod(socket_path, 0o660)
    srv.listen(8)
    srv.settimeout(0.5)

    stop_event = threading.Event()

    def _handle_sig(_signum, _frame):
        stop_event.set()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, _handle_sig)
        signal.signal(signal.SIGINT, _handle_sig)

    def _handle_client(conn: socket.socket) -> None:
        try:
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
