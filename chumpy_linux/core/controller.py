"""Unified TunnelController supporting TUN, PROXY, and MIXED modes."""

from __future__ import annotations

import ipaddress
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
from .xray_config import TUN_DNS_PEER_V4, ZAPRET_FWMARK, build_full_config
from .xray_stats import StatsTracker
from .zapret_engine import bundled_zapret_assets_dir, resolve_nfqws_binary


SYSTEM_DAEMON_SOCK = Path("/run/chumpy/chumpyd.sock")


def _resolve_outbound_hosts(profiles: list[Profile]) -> dict[str, list[str]]:
    """Pre-resolve proxy hostnames before TUN hijacks system DNS."""
    hosts: dict[str, list[str]] = {}
    for prof in profiles:
        host = (prof.server or "").strip()
        if not host or host in hosts:
            continue
        try:
            ipaddress.ip_address(host.strip("[]"))
            continue
        except ValueError:
            pass
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
            ips = list(dict.fromkeys(info[4][0] for info in infos if info[4]))
            if ips:
                hosts[host] = ips
        except OSError:
            pass
    return hosts


def _discover_physical_dns() -> list[str]:
    """Read upstream physical DNS IPs (excluding loopback and TUN peer subnets)."""
    found: list[str] = []
    for path in (Path("/run/systemd/resolve/resolv.conf"), Path("/etc/resolv.conf")):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            parts = line.strip().split()
            if len(parts) < 2 or parts[0] != "nameserver":
                continue
            cand = parts[1].split("%", 1)[0]
            try:
                ip_obj = ipaddress.ip_address(cand)
            except ValueError:
                continue
            if ip_obj.version != 4 or ip_obj.is_loopback or ip_obj.is_link_local:
                continue
            if ip_obj in ipaddress.IPv4Network("172.18.0.0/15"):
                continue
            if cand not in found:
                found.append(cand)
        if found:
            break
    return found or ["77.88.8.8", "1.1.1.1"]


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
        raw = b"".join(chunks).decode("utf-8").strip()
        if not raw:
            raise RuntimeError("Empty daemon response")
        return json.loads(raw)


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
        self._op_lock = threading.RLock()

        self.state = TunnelState.DOWN
        self.error: str | None = None
        self.active_mode: TunnelMode = storage.load_connection_settings().tunnel_mode
        self.active_profile_id: str | None = None
        self.active_socks_port: int = 0
        self.active_http_port: int = 0
        self.active_api_port: int = 0
        self.live_ping_ms: int | None = None
        self.zapret_active: bool = False
        self.stats = StatsTracker()

        self._local_runner = TunSessionRunner()
        self._daemon_sock: Path | None = None
        self._pkexec_proc: subprocess.Popen | None = None
        self._stop_threads = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._session_gen = 0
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

    def _is_cancelled(self, gen: int) -> bool:
        with self._lock:
            return self._session_gen != gen

    def _terminate_pkexec(self) -> None:
        with self._lock:
            proc = self._pkexec_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _join_monitor(self, timeout: float = 2.0) -> None:
        with self._lock:
            mt = self._monitor_thread
        if mt is not None and mt.is_alive() and mt is not threading.current_thread():
            mt.join(timeout=timeout)

    def connect(self, profile: Profile | None = None) -> None:
        with self._lock:
            if self.state == TunnelState.DISCONNECTING:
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

            self._session_gen += 1
            gen = self._session_gen
            self._stop_threads.set()
            self._user_requested_disconnect = False
            self.error = None
            self.state = TunnelState.CONNECTING
            self.active_mode = conn.tunnel_mode
            self.active_profile_id = target.id
            self._terminate_pkexec()
            self._on_state_change()

            t = threading.Thread(
                target=self._connect_worker, args=(target, conn, gen), daemon=True
            )
            self._worker_thread = t
            t.start()

    def _connect_worker(self, target: Profile, conn: ConnectionSettings, gen: int) -> None:
        try:
            if self._is_cancelled(gen):
                return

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

            needs_tun = conn.tunnel_mode in (TunnelMode.TUN, TunnelMode.MIXED)
            xray_bin = resolve_xray_binary()

            with self._op_lock:
                self._stop_threads.set()
                self._join_monitor()
                if self._is_cancelled(gen):
                    return
                self._flush_daily_traffic(force=True)
                # Tear down any previous TUN/DNS hijack before resolving next server's hostnames.
                self._teardown_backend()
                if self._is_cancelled(gen):
                    return

                dns_hosts = _resolve_outbound_hosts(members or [target]) if needs_tun else None
                direct_dns = _discover_physical_dns() if needs_tun else None
                effective_zapret = bool(conn.zapret_compat or conn.zapret_apps)
                can_mark = needs_tun or os.geteuid() == 0
                zapret_mark = ZAPRET_FWMARK if (effective_zapret and can_mark) else 0
                direct_no_zapret_mark = ZAPRET_FWMARK if (effective_zapret and conn.direct_apps and can_mark) else 0
                nfqws_bin: str | None = None
                if needs_tun and effective_zapret:
                    try:
                        nfqws_bin = str(resolve_nfqws_binary())
                    except Exception:
                        nfqws_bin = None

                raw_cfg = build_full_config(
                    target,
                    conn,
                    members=members,
                    api_port=api_port,
                    socks_port=socks_port,
                    http_port=http_port,
                    dns_hosts=dns_hosts,
                    direct_dns_servers=direct_dns,
                    zapret_mark=zapret_mark,
                    direct_no_zapret_mark=direct_no_zapret_mark,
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
                if self._is_cancelled(gen):
                    return

                if needs_tun:
                    sock = self._ensure_tun_daemon(gen)
                    if self._is_cancelled(gen):
                        self._teardown_backend()
                        return
                    res = _daemon_rpc(
                        sock,
                        {
                            "cmd": "start",
                            "config_json": prepared_cfg,
                            "assets_dir": str(self.storage.xray_assets_dir),
                            "xray_bin": str(xray_bin),
                            "api_port": api_port,
                            "tun_name": conn.tun_name,
                            "dns_servers": [TUN_DNS_PEER_V4],
                            "zapret_compat": effective_zapret,
                            "zapret_strategy": conn.zapret_strategy,
                            "zapret_assets_dir": str(bundled_zapret_assets_dir()),
                            "nfqws_bin": nfqws_bin,
                        },
                        timeout=12.0,
                    )
                    if not res.get("ok"):
                        raise RuntimeError(res.get("error") or "TUN daemon failed to start")
                    with self._lock:
                        self._daemon_sock = sock
                else:
                    with self._lock:
                        self._daemon_sock = None
                    self._local_runner.start(
                        config_json=prepared_cfg,
                        assets_dir=str(self.storage.xray_assets_dir),
                        xray_bin_path=str(xray_bin),
                        api_port=api_port,
                    )

                if self._is_cancelled(gen):
                    self._teardown_backend()
                    return

                if conn.tunnel_mode == TunnelMode.PROXY or (
                    conn.tunnel_mode == TunnelMode.MIXED and conn.set_system_proxy
                ):
                    apply_desktop_proxy(socks_port, http_port, self.storage.config_dir)
                else:
                    clear_desktop_proxy(self.storage.config_dir)

                with self._lock:
                    if self._is_cancelled(gen):
                        self._teardown_backend()
                        return
                    self.active_api_port = api_port
                    self.active_socks_port = socks_port
                    self.active_http_port = http_port
                    self.live_ping_ms = None
                    self.zapret_active = bool(res.get("zapret_running")) if needs_tun else False
                    self.stats.reset_for_connect()
                    self._last_daily_flush = time.monotonic()
                    self._pending_daily_rx = 0
                    self._pending_daily_tx = 0
                    self.state = TunnelState.UP
                    self.storage.update_profile_state(target.id, last_used_at=int(time.time() * 1000))
                    self._start_monitor(gen)
                    self._on_state_change()

            send_notification("Chumpy", f"Connected ({conn.tunnel_mode.value}) · {target.display_label()}")
        except Exception as exc:
            if self._is_cancelled(gen):
                return
            with self._op_lock:
                self._teardown_backend()
            with self._lock:
                if self._is_cancelled(gen):
                    return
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
            self._session_gen += 1
            self._user_requested_disconnect = True
            self._stop_threads.set()
            self._terminate_pkexec()
            self.state = TunnelState.DISCONNECTING
            self._on_state_change()
            t = threading.Thread(target=self._disconnect_worker, daemon=True)
            self._worker_thread = t
            t.start()

    def shutdown(self, wait_timeout: float = 5.0) -> None:
        """Synchronously stop active tunnel, threads, DNS, and desktop proxy on exit."""
        with self._lock:
            self._session_gen += 1
            self._user_requested_disconnect = True
            self._stop_threads.set()
            self._terminate_pkexec()
            cur_worker = self._worker_thread
        if cur_worker is not None and cur_worker.is_alive() and cur_worker is not threading.current_thread():
            cur_worker.join(timeout=wait_timeout)
        self._join_monitor(timeout=min(wait_timeout, 2.0))
        with self._op_lock:
            self._flush_daily_traffic(force=True)
            self._teardown_backend()
        with self._lock:
            self.stats.mark_disconnected()
            self.state = TunnelState.DOWN
            self.live_ping_ms = None
            self.zapret_active = False
            self.active_socks_port = 0
            self.active_http_port = 0
            self.active_api_port = 0

    def _disconnect_worker(self) -> None:
        self._stop_threads.set()
        self._join_monitor()
        with self._op_lock:
            self._flush_daily_traffic(force=True)
            self._teardown_backend()
            with self._lock:
                if self.state == TunnelState.DISCONNECTING:
                    self.stats.mark_disconnected()
                    self.state = TunnelState.DOWN
                    self.live_ping_ms = None
                    self.zapret_active = False
                    self.active_socks_port = 0
                    self.active_http_port = 0
                    self.active_api_port = 0
                    self._on_state_change()

    def _teardown_backend(self) -> None:
        clear_desktop_proxy(self.storage.config_dir)
        self._local_runner.stop()
        with self._lock:
            sock = self._daemon_sock
            self._daemon_sock = None
            pk = self._pkexec_proc
            self._pkexec_proc = None
        if sock is not None:
            try:
                _daemon_rpc(sock, {"cmd": "stop"}, timeout=4.0)
            except Exception:
                pass
        if pk is not None:
            if pk.poll() is None:
                try:
                    pk.terminate()
                except Exception:
                    pass
            try:
                pk.wait(timeout=1.5)
            except Exception:
                try:
                    pk.kill()
                except Exception:
                    pass

    def _ensure_tun_daemon(self, gen: int | None = None) -> Path:
        cancel_fn = (lambda: self._is_cancelled(gen)) if gen is not None else (lambda: False)
        if os.geteuid() == 0:
            sock = user_daemon_socket()
            sock.parent.mkdir(parents=True, exist_ok=True)
            if not self._ping_daemon(sock):
                subprocess.Popen(
                    [sys.executable, "-m", "chumpy_linux.core.daemon", "--socket", str(sock), "--oneshot"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._wait_daemon(sock, cancel_fn=cancel_fn)
            return sock

        if SYSTEM_DAEMON_SOCK.exists() and self._ping_daemon(SYSTEM_DAEMON_SOCK):
            return SYSTEM_DAEMON_SOCK

        sock = user_daemon_socket()
        sock.parent.mkdir(parents=True, exist_ok=True)
        if self._ping_daemon(sock):
            return sock

        pkexec = shutil.which("pkexec")
        if not pkexec:
            raise RuntimeError("pkexec not found and chumpyd service is not running")

        project_root = str(Path(__file__).resolve().parent.parent.parent)
        proc = subprocess.Popen(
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
        with self._lock:
            self._pkexec_proc = proc
        self._wait_daemon(sock, proc=proc, timeout=45.0, cancel_fn=cancel_fn)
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
        cls,
        sock: Path,
        proc: subprocess.Popen | None = None,
        timeout: float = 10.0,
        cancel_fn: Callable[[], bool] | None = None,
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cancel_fn and cancel_fn():
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                raise RuntimeError("Connection cancelled")
            if cls._ping_daemon(sock):
                return
            if proc is not None and proc.poll() is not None:
                err = proc.stderr.read().strip() if proc.stderr else ""
                raise RuntimeError(err or "TUN authorization cancelled or failed")
            time.sleep(0.15)
        raise RuntimeError("Timed out waiting for TUN daemon")

    def _start_monitor(self, gen: int) -> None:
        self._stop_threads.clear()
        self._monitor_thread = threading.Thread(target=self._monitor_loop, args=(gen,), daemon=True)
        self._monitor_thread.start()

    def _monitor_loop(self, gen: int) -> None:
        # Wait 1.0s before first traffic/ping sample so handshakes settle quickly.
        if self._stop_threads.wait(1.0):
            return
        while not self._stop_threads.is_set():
            iter_started = time.monotonic()
            with self._lock:
                if self._session_gen != gen or self.state != TunnelState.UP:
                    return
            alive = self._backend_alive()
            if not alive:
                self._handle_unexpected_drop(gen)
                return

            totals = self._query_totals()
            if totals is not None:
                rx_d, tx_d = self.stats.ingest_cumulative(totals[0], totals[1])
                self._pending_daily_rx += rx_d
                self._pending_daily_tx += tx_d
                self._flush_daily_traffic(force=False)

            self.refresh_live_ping(notify=False)
            self._on_state_change()

            remaining = max(0.2, 5.0 - (time.monotonic() - iter_started))
            if self._stop_threads.wait(remaining):
                return

    def _backend_alive(self) -> bool:
        with self._lock:
            sock = self._daemon_sock
        if sock is not None:
            try:
                res = _daemon_rpc(sock, {"cmd": "status"}, timeout=1.5)
                ok = bool(res.get("ok") and res.get("running"))
                self.zapret_active = bool(res.get("zapret_running")) if ok else False
                return ok
            except Exception:
                self.zapret_active = False
                return False
        self.zapret_active = False
        return self._local_runner.is_running()

    def _query_totals(self) -> tuple[int, int] | None:
        with self._lock:
            sock = self._daemon_sock
        if sock is not None:
            try:
                res = _daemon_rpc(sock, {"cmd": "stats"}, timeout=2.0)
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

    def refresh_live_ping(self, *, notify: bool = True) -> None:
        with self._lock:
            if self.state != TunnelState.UP or self.active_socks_port <= 0:
                return
            port = self.active_socks_port
        conn = self.storage.load_connection_settings()
        ms = probe_via_socks5(port, conn.delay_test_url, timeout=4.5)
        with self._lock:
            if self.state != TunnelState.UP:
                return
            self.live_ping_ms = ms
        self.stats.record_probe(ms is not None)
        if notify:
            self._on_state_change()

    def _handle_unexpected_drop(self, gen: int | None = None) -> None:
        with self._lock:
            if gen is not None and self._session_gen != gen:
                return
            if self._user_requested_disconnect or self.state != TunnelState.UP:
                return
        with self._op_lock:
            with self._lock:
                if (gen is not None and self._session_gen != gen) or self._user_requested_disconnect:
                    return
            self._flush_daily_traffic(force=True)
            self._teardown_backend()
            conn = self.storage.load_connection_settings()
            with self._lock:
                if (gen is not None and self._session_gen != gen) or self._user_requested_disconnect:
                    return
                self.stats.mark_disconnected()
                self.state = TunnelState.DOWN
                self.live_ping_ms = None
                self.zapret_active = False
                self.active_socks_port = 0
                self.active_http_port = 0
                self.active_api_port = 0
                self._on_state_change()

        if conn.auto_reconnect:
            send_notification("Chumpy", "Tunnel dropped — reconnecting…")
            if self._stop_threads.wait(1.0):
                return
            if not self._is_cancelled(gen) if gen is not None else True:
                self.connect()
        else:
            send_notification("Chumpy", "Tunnel disconnected unexpectedly", urgency="critical")
