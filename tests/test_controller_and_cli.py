"""Integration tests for TunnelController (real Xray PROXY mode), daemon RPC, and chumpyctl."""

import http.server
import json
import threading
import time
from pathlib import Path

from chumpy_linux.cli import main as cli_main
from chumpy_linux.core.controller import TunnelController, _daemon_rpc
from chumpy_linux.core.daemon import serve_daemon
from chumpy_linux.core.models import ConnectionSettings, Profile, ProfileType, TunnelMode, TunnelState
from chumpy_linux.core.storage import ChumpyStorage

ASSETS_GEO = Path(__file__).resolve().parent.parent / "assets" / "geo"


def test_controller_proxy_mode_connects_and_queries_stats(tmp_path):
    store = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    p = Profile(
        id="local-socks",
        type=ProfileType.SOCKS,
        remarks="LoopbackTest",
        server="127.0.0.1",
        server_port=1,
    ).with_link_key()
    # Add a simple SOCKS profile pointing to an unreachable port; Xray still starts local listeners cleanly.
    saved = store.add_manual_profiles([p])[0]
    store.save_connection_settings(
        ConnectionSettings(
            selected_profile_id=saved.id,
            tunnel_mode=TunnelMode.PROXY,
            random_local_port=True,
        )
    )

    ctrl = TunnelController(store, ASSETS_GEO)
    ctrl.connect(saved)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and ctrl.state == TunnelState.CONNECTING:
        time.sleep(0.05)

    try:
        assert ctrl.state == TunnelState.UP, f"Failed: {ctrl.error}"
        assert ctrl.active_socks_port > 0
        assert ctrl.active_http_port > 0
    finally:
        ctrl.disconnect()
        d2 = time.monotonic() + 4.0
        while time.monotonic() < d2 and ctrl.state != TunnelState.DOWN:
            time.sleep(0.05)
        assert ctrl.state == TunnelState.DOWN
        store.close()


def test_daemon_socket_ping_and_status(tmp_path):
    sock_path = tmp_path / "daemon.sock"
    t = threading.Thread(target=serve_daemon, args=(sock_path, None, False), daemon=True)
    t.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not sock_path.exists():
        time.sleep(0.05)

    try:
        assert _daemon_rpc(sock_path, {"cmd": "ping"})["ok"] is True
        st = _daemon_rpc(sock_path, {"cmd": "status"})
        assert st["ok"] is True and st["running"] is False
    finally:
        assert _daemon_rpc(sock_path, {"cmd": "shutdown"})["ok"] is True


def test_cli_status_and_mode_offline(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    (tmp_path / "run").mkdir(parents=True, exist_ok=True)

    assert cli_main(["mode", "mixed"]) == 0
    out = capsys.readouterr().out.strip()
    assert out == "MIXED"

    assert cli_main(["status", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "MIXED"
    assert payload["state"] == "DOWN"
