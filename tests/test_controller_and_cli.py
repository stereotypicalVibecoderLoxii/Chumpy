"""Integration tests for TunnelController (real Xray PROXY mode), daemon RPC, and chumpyctl."""

import json
import threading
import time
from pathlib import Path

from chumpy_linux.cli import main as cli_main
from chumpy_linux.core.controller import TunnelController, _daemon_rpc
from chumpy_linux.core.daemon import TunSessionRunner, serve_daemon
from chumpy_linux.core.desktop_proxy import apply_desktop_proxy, clear_desktop_proxy
from chumpy_linux.core.models import ConnectionSettings, Profile, ProfileType, TunnelMode, TunnelState
from chumpy_linux.core.storage import ChumpyStorage
from chumpy_linux.gui.bridge import ChumpyBridge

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


def test_desktop_proxy_does_not_clobber_without_backup(monkeypatch, tmp_path):
    calls: list[list[str]] = []
    monkeypatch.setattr("chumpy_linux.core.desktop_proxy.shutil.which", lambda name: name)
    monkeypatch.setattr(
        "chumpy_linux.core.desktop_proxy._run_quiet",
        lambda cmd: calls.append(cmd) or ("'none'" if cmd[:2] == ["gsettings", "get"] else "0"),
    )

    # Calling clear_desktop_proxy when Chumpy never applied proxy (no backup file) must NOT touch gsettings/kwriteconfig6.
    clear_desktop_proxy(tmp_path)
    assert calls == []

    # After apply_desktop_proxy writes proxy-backup.json, clear_desktop_proxy restores from backup.
    apply_desktop_proxy(10808, 10809, tmp_path)
    assert (tmp_path / "proxy-backup.json").is_file()
    calls.clear()
    clear_desktop_proxy(tmp_path)
    assert any(c[:3] == ["gsettings", "set", "org.gnome.system.proxy"] for c in calls)


def test_daemon_rejects_untrusted_xray_bin_and_prevents_late_dns_after_stop(monkeypatch, tmp_path):
    sock_path = tmp_path / "daemon.sock"
    t = threading.Thread(target=serve_daemon, args=(sock_path, None, False), daemon=True)
    t.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not sock_path.exists():
        time.sleep(0.05)

    try:
        bad = _daemon_rpc(
            sock_path,
            {
                "cmd": "start",
                "config_json": "{}",
                "assets_dir": str(ASSETS_GEO),
                "xray_bin": "/tmp/evil-xray-binary",
            },
        )
        assert bad["ok"] is False
    finally:
        _daemon_rpc(sock_path, {"cmd": "shutdown"})
        t.join(timeout=2.0)

    # TunSessionRunner.start() aborted by concurrent stop() must NOT apply DNS afterward.
    runner = TunSessionRunner()
    dns_calls: list[tuple] = []
    monkeypatch.setattr(runner, "_apply_dns", lambda name, servers: dns_calls.append((name, servers)))
    monkeypatch.setattr("chumpy_linux.core.daemon.time.sleep", lambda _s: runner.stop())
    try:
        runner.start(
            config_json=json.dumps({"inbounds": [], "outbounds": [{"tag": "d", "protocol": "freedom"}]}),
            assets_dir=str(ASSETS_GEO),
            tun_name="chumpy-race",
            dns_servers=["1.1.1.1"],
        )
    except Exception:
        pass
    assert dns_calls == []


def test_controller_disconnect_cancels_inflight_connect_and_shutdown_cleans_up(monkeypatch, tmp_path):
    store = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    p = Profile(
        id="p-race",
        type=ProfileType.SOCKS,
        remarks="RaceTest",
        server="127.0.0.1",
        server_port=1,
    ).with_link_key()
    saved = store.add_manual_profiles([p])[0]
    store.save_connection_settings(
        ConnectionSettings(selected_profile_id=saved.id, tunnel_mode=TunnelMode.PROXY, random_local_port=True)
    )

    ctrl = TunnelController(store, ASSETS_GEO)
    entered_geodata = threading.Event()
    release_geodata = threading.Event()

    def slow_geodata(raw_cfg, **_kwargs):
        entered_geodata.set()
        release_geodata.wait(timeout=2.0)
        return raw_cfg

    monkeypatch.setattr("chumpy_linux.core.controller.prepare_config_geodata", slow_geodata)
    ctrl.connect(saved)
    assert entered_geodata.wait(timeout=2.0)
    ctrl.disconnect()
    release_geodata.set()

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and ctrl.state != TunnelState.DOWN:
        time.sleep(0.05)
    assert ctrl.state == TunnelState.DOWN
    assert not ctrl._local_runner.is_running()
    ctrl.shutdown()
    store.close()


def test_controller_switch_profile_while_up_does_not_trigger_drop_notification(tmp_path):
    store = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    p1 = Profile(id="p1", type=ProfileType.SOCKS, remarks="S1", server="127.0.0.1", server_port=1).with_link_key()
    p2 = Profile(id="p2", type=ProfileType.SOCKS, remarks="S2", server="127.0.0.1", server_port=2).with_link_key()
    saved = store.add_manual_profiles([p1, p2])
    store.save_connection_settings(
        ConnectionSettings(selected_profile_id=saved[0].id, tunnel_mode=TunnelMode.PROXY, random_local_port=True)
    )

    ctrl = TunnelController(store, ASSETS_GEO)
    drops: list[str] = []
    orig_drop = ctrl._handle_unexpected_drop
    ctrl._handle_unexpected_drop = lambda *a, **kw: (drops.append("drop"), orig_drop(*a, **kw))

    ctrl.connect(saved[0])
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and ctrl.state != TunnelState.UP:
        time.sleep(0.05)
    assert ctrl.state == TunnelState.UP

    ctrl.connect(saved[1])
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and (ctrl.state != TunnelState.UP or ctrl.active_profile_id != saved[1].id):
        time.sleep(0.05)
    time.sleep(0.2)
    assert ctrl.state == TunnelState.UP
    assert drops == []
    ctrl.shutdown()
    store.close()


def test_cli_servers_compatible_with_live_bridge_ipc(monkeypatch, tmp_path, capsys):
    from PySide6 import QtWidgets

    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["chumpy-cli-test"])
    store = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    p = Profile(type=ProfileType.VLESS, remarks="🇫🇮 Node 1", server="198.51.100.1", server_port=443, password="u1").with_link_key()
    store.add_manual_profiles([p])
    bridge = ChumpyBridge(storage=store, assets_dir=ASSETS_GEO.parent)

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setattr("chumpy_linux.cli.send_gui_command", lambda cmd, timeout=5.0: bridge.handle_ipc_command(cmd))

    assert cli_main(["servers"]) == 0
    out = capsys.readouterr().out
    assert "Node 1" in out

    assert cli_main(["servers", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["name"] == "Node 1"
    assert "ping_ms" in rows[0]

    bridge.controller.shutdown()
    store.close()

