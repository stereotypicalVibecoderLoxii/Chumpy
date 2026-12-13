"""Unified TunnelController supporting TUN, PROXY, and MIXED modes."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from .daemon import TunSessionRunner, resolve_xray_binary
from .desktop_proxy import apply_desktop_proxy, clear_desktop_proxy
from .geodata import prepare_config_geodata
from .latency import find_free_ports, probe_via_socks5
from .models import ConnectionSettings, Profile, ProfileType, TunnelMode, TunnelState
from .storage import ChumpyStorage
from .subscription_service import download_file
from .wayland import runtime_socket_dir, send_notification
from .xray_config import build_full_config
from .xray_stats import StatsTracker


SYSTEM_DAEMON_SOCK = Path("/run/chumpy/chumpyd.sock")


def user_daemon_socket() -> Path:
    return runtime_socket_dir() / "chumpyd-user.sock"


def _daemon_rpc(sock_path: Path, payload: dict, timeout: float = 10.0) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(sock_path))
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            if b"\n" in chunk:
                break
        return json.loads(b"".join(chunks).decode("utf-8"))


class TunnelController:
    """Manages Xray lifecycle across PROXY (unprivileged), TUN, and MIXED modes."""

    def __init__(
        self,
        storage: ChumpyStorage,
        bundled_assets_dir: Path,
        on_state_change: Callable[[], None] | None = None,
    ) -> None:
        self.storage = storage
        self.bundled_assets_dir = bundled_assets_dir
        self._on_state_change = on_state_change or (lambda: None)
        self._lock = threading.RLock()

        self.state = TunnelState.DOWN
        self.error: str | None = None
        self.active_mode: TunnelMode = storage.load_connection_settings().tunnel_mode
        self.active_profile_id: str | None = None
        self.active_socks_port: int = 0
        self.active_http_port: int = 0
        self.active_api_port: int = 0
        self.live_ping_ms: int | None = None
        self.stats = StatsTracker()

        self._local_runner = TunSessionRunner()
        self._daemon_sock: Path | None = None
        self._pkexec_proc: subprocess.Popen | None = None
        self._stop_threads = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._user_requested_disconnect = False
        self._last_daily_flush = 0.0
        self._pending_daily_rx = 0
        self._pending_daily_tx = 0

    def core_version(self) -> str:
        try:
            xray = resolve_xray_binary()
            res = subprocess.run([str(xray), "version"], capture_output=True, text=True, timeout=2.0)
            first = (res.stdout or "").splitlines()[0].strip()
            return first or "Xray"
        except Exception:
            return "Xray missing"

    def logs_text(self) -> str:
        if self._daemon_sock is not None:
            try:
                res = _daemon_rpc(self._daemon_sock, {"cmd": "logs"}, timeout=2.0)
                if res.get("ok"):
                    return str(res.get("logs") or "")
            except Exception:
                pass
        return self._local_runner.logs.text()

    def connect(self, profile: Profile | None = None) -> None:
        with self._lock:
            if self.state in (TunnelState.CONNECTING, TunnelState.DISCONNECTING):
                return
            conn = self.storage.load_connection_settings()
            target = profile or (
                self.storage.get_profile(conn.selected_profile_id)
                if conn.selected_profile_id
                else None
            )
            if target is None:
                self.error = "No server selected"
                self._on_state_change()
                return
            if target.type == ProfileType.NAIVE:
                self.error = "NaiveProxy is not supported by Xray-core"
                self._on_state_change()
                return

            self._user_requested_disconnect = False
            self.error = None
            self.state = TunnelState.CONNECTING
            self.active_mode = conn.tunnel_mode
            self.active_profile_id = target.id
            self._on_state_change()

        threading.Thread(
            target=self._connect_worker, args=(target, conn), daemon=True
        ).start()

    def _connect_worker(self, target: Profile, conn: ConnectionSettings) -> None:
        try:
            # Ensure previous session is torn down cleanly first.
            self._teardown_backend()

            members: list[Profile] = []
            if target.type == ProfileType.BALANCER:
                members = self.storage.resolve_balancer_members(target)
                if not members:
                    raise RuntimeError("Balancer has no usable servers")

            if conn.random_local_port:
                api_port, socks_port, http_port = find_free_ports(3)
            else:
                api_port = find_free_ports(1)[0]
                socks_port = conn.local_socks_port
                http_port = conn.local_http_port

            raw_cfg = build_full_config(
                target,
                conn,
                members=members,
                api_port=api_port,
                socks_port=socks_port,
                http_port=http_port,
            )

            allow_fallback = conn.routing_mode.name == "GLOBAL" and bool(target.routing_rules.strip())
            prepared_cfg = prepare_config_geodata(
                raw_cfg,
                runtime_dir=self.storage.xray_assets_dir,
                bundled_dir=self.bundled_assets_dir,
                sources=target.geodata_sources,
                allow_standard_fallback=allow_fallback,
                overrides=conn.custom_routing.geodata_overrides,
                source_overrides=conn.custom_routing.geodata_sources,
                fetch_fn=lambda url, dst: download_file(url, dst),
            )

            xray_bin = resolve_xray_binary()
            needs_tun = conn.tunnel_mode in (TunnelMode.TUN, TunnelMode.MIXED)

            if needs_tun:
                sock = self._ensure_tun_daemon()
                res = _daemon_rpc(
                    sock,
                    {
                        "cmd": "start",
                        "config_json": prepared_cfg,
                        "assets_dir": str(self.storage.xray_assets_dir),
                        "xray_bin": str(xray_bin),
                        "api_port": api_port,
                        "tun_name": conn.tun_name,
                        "dns_servers": list(conn.dns_servers),
                    },
                    timeout=12.0,
                )
                if not res.get("ok"):
                    raise RuntimeError(res.get("error") or "TUN daemon failed to start")
                self._daemon_sock = sock
            else:
                self._daemon_sock = None
                self._local_runner.start(
                    config_json=prepared_cfg,
                    assets_dir=str(self.storage.xray_assets_dir),
                    xray_bin_path=str(xray_bin),
                    api_port=api_port,
                )

            if conn.tunnel_mode == TunnelMode.PROXY or (
                conn.tunnel_mode == TunnelMode.MIXED and conn.set_system_proxy
            ):
                apply_desktop_proxy(socks_port, http_port, self.storage.config_dir)
            else:
                clear_desktop_proxy(self.storage.config_dir)

            with self._lock:
                self.active_api_port = api_port
                self.active_socks_port = socks_port
                self.active_http_port = http_port
                self.live_ping_ms = None
                self.stats.reset_for_connect()
                self._last_daily_flush = time.monotonic()
                self._pending_daily_rx = 0
                self._pending_daily_tx = 0
                self.state = TunnelState.UP
                self.storage.update_profile_state(target.id, last_used_at=int(time.time() * 1000))
                self._start_monitor()
                self._on_state_change()

            send_notification("Chumpy", f"Connected ({conn.tunnel_mode.value}) · {target.display_label()}")
        except Exception as exc:
            self._teardown_backend()
            with self._lock:
                self.state = TunnelState.DOWN
                self.error = str(exc) or exc.__class__.__name__
                self.active_socks_port = 0
                self.active_http_port = 0
                self.active_api_port = 0
                self._on_state_change()

    def disconnect(self) -> None:
        with self._lock:
            if self.state == TunnelState.DOWN:
                return
            self._user_requested_disconnect = True
            self.state = TunnelState.DISCONNECTING
            self._on_state_change()
        threading.Thread(target=self._disconnect_worker, daemon=True).start()

    def _disconnect_worker(self) -> None:
        self._stop_threads.set()
        self._flush_daily_traffic(force=True)
        self._teardown_backend()
        with self._lock:
            self.stats.mark_disconnected()
            self.state = TunnelState.DOWN
            self.live_ping_ms = None
            self.active_socks_port = 0
            self.active_http_port = 0
            self.active_api_port = 0
            self._on_state_change()

    def _teardown_backend(self) -> None:
        clear_desktop_proxy(self.storage.config_dir)
        self._local_runner.stop()
        if self._daemon_sock is not None:
            try:
                _daemon_rpc(self._daemon_sock, {"cmd": "stop"}, timeout=4.0)
            except Exception:
                pass
            self._daemon_sock = None
        if self._pkexec_proc is not None:
            try:
                self._pkexec_proc.wait(timeout=1.5)
            except Exception:
                pass
            self._pkexec_proc = None

    def _ensure_tun_daemon(self) -> Path:
        if os.geteuid() == 0:
            sock = user_daemon_socket()
            if not self._ping_daemon(sock):
                subprocess.Popen(
                    [sys.executable, "-m", "chumpy_linux.core.daemon", "--socket", str(sock), "--oneshot"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._wait_daemon(sock)
            return sock

        if SYSTEM_DAEMON_SOCK.exists() and self._ping_daemon(SYSTEM_DAEMON_SOCK):
            return SYSTEM_DAEMON_SOCK

        sock = user_daemon_socket()
        if self._ping_daemon(sock):
            return sock

        pkexec = shutil.which("pkexec")
        if not pkexec:
            raise RuntimeError("pkexec not found and chumpyd service is not running")

        project_root = str(Path(__file__).resolve().parent.parent.parent)
        self._pkexec_proc = subprocess.Popen(
            [
                pkexec,
                sys.executable,
                "-c",
                (
                    f"import sys; sys.path.insert(0, {project_root!r}); "
                    "from chumpy_linux.core.daemon import main; sys.exit(main())"
                ),
                "--socket",
                str(sock),
                "--uid",
                str(os.getuid()),
                "--oneshot",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._wait_daemon(sock, proc=self._pkexec_proc, timeout=45.0)
        return sock

    @staticmethod
    def _ping_daemon(sock: Path) -> bool:
        if not sock.exists():
            return False
        try:
            res = _daemon_rpc(sock, {"cmd": "ping"}, timeout=1.0)
            return bool(res.get("ok"))
        except Exception:
            return False

    @classmethod
    def _wait_daemon(
        cls, sock: Path, proc: subprocess.Popen | None = None, timeout: float = 10.0
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cls._ping_daemon(sock):
                return
            if proc is not None and proc.poll() is not None:
                err = proc.stderr.read().strip() if proc.stderr else ""
                raise RuntimeError(err or "TUN authorization cancelled or failed")
            time.sleep(0.15)
        raise RuntimeError("Timed out waiting for TUN daemon")

    def _start_monitor(self) -> None:
        self._stop_threads.clear()
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()

    def _monitor_loop(self) -> None:
        last_ping_at = 0.0
        # Wait 2.5s before first traffic/ping sample so handshakes settle.
        if self._stop_threads.wait(2.5):
            return
        while not self._stop_threads.is_set() and self.state == TunnelState.UP:
            alive = self._backend_alive()
            if not alive:
                self._handle_unexpected_drop()
                return

            totals = self._query_totals()
            if totals is not None:
                rx_d, tx_d = self.stats.ingest_cumulative(totals[0], totals[1])
                self._pending_daily_rx += rx_d
                self._pending_daily_tx += tx_d
                self._flush_daily_traffic(force=False)

            now = time.monotonic()
            if now - last_ping_at >= 15.0:
                last_ping_at = now
                self.refresh_live_ping()

            self._on_state_change()
            if self._stop_threads.wait(1.0):
                return

    def _backend_alive(self) -> bool:
        if self._daemon_sock is not None:
            try:
                res = _daemon_rpc(self._daemon_sock, {"cmd": "status"}, timeout=1.5)
                return bool(res.get("ok") and res.get("running"))
            except Exception:
                return False
        return self._local_runner.is_running()

    def _query_totals(self) -> tuple[int, int] | None:
        if self._daemon_sock is not None:
            try:
                res = _daemon_rpc(self._daemon_sock, {"cmd": "stats"}, timeout=2.0)
                if res.get("ok") and res.get("rx") is not None and res.get("tx") is not None:
                    return int(res["rx"]), int(res["tx"])
            except Exception:
                pass
            return None
        return self._local_runner.stats()

    def _flush_daily_traffic(self, force: bool) -> None:
        now = time.monotonic()
        if not force and now - self._last_daily_flush < 30.0:
            return
        self._last_daily_flush = now
        if self._pending_daily_rx > 0 or self._pending_daily_tx > 0:
            self.storage.record_daily_traffic(self._pending_daily_rx, self._pending_daily_tx)
            self._pending_daily_rx = 0
            self._pending_daily_tx = 0

    def refresh_live_ping(self) -> None:
        if self.state != TunnelState.UP or self.active_socks_port <= 0:
            return
        conn = self.storage.load_connection_settings()
        ms = probe_via_socks5(self.active_socks_port, conn.delay_test_url, timeout=4.5)
        self.live_ping_ms = ms
        self.stats.record_probe(ms is not None)
        self._on_state_change()

    def _handle_unexpected_drop(self) -> None:
        self._flush_daily_traffic(force=True)
        self._teardown_backend()
        conn = self.storage.load_connection_settings()
        with self._lock:
            self.stats.mark_disconnected()
            self.state = TunnelState.DOWN
            self.live_ping_ms = None
            self._on_state_change()

        if conn.auto_reconnect and not self._user_requested_disconnect:
            send_notification("Chumpy", "Tunnel dropped — reconnecting…")
            time.sleep(1.0)
            self.connect()
        else:
            send_notification("Chumpy", "Tunnel disconnected unexpectedly", urgency="critical")
