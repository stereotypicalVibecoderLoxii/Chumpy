"""Tests for SQLite subscription/profile storage, linkKey diffing, and settings."""

from chumpy_linux.core.models import (
    STANDALONE_SUBSCRIPTION_ID,
    ConnectionSettings,
    Profile,
    ProfileType,
    Subscription,
    TunnelMode,
    UiSettings,
)
from chumpy_linux.core.storage import ChumpyStorage


def test_subscription_replace_preserves_state_via_link_key(tmp_path):
    store = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    sub = Subscription(id="sub1", name="TestSub", url="https://example.com/sub")
    store.upsert_subscription(sub)

    p1 = Profile(
        type=ProfileType.VLESS,
        remarks="FI",
        server="1.1.1.1",
        server_port=443,
        password="u1",
    ).with_link_key()
    p2 = Profile(
        type=ProfileType.TROJAN,
        remarks="DE",
        server="2.2.2.2",
        server_port=443,
        password="pw",
    ).with_link_key()
    saved = store.replace_subscription_profiles("sub1", [p1, p2])
    assert len(saved) == 2

    store.update_profile_state(
        saved[0].id, test_delay_millis=42, pinned=True, concealed=True, last_used_at=12345
    )

    # Refresh subscription: p1 survives with new remarks/order, p2 replaced by p3.
    p1_updated = Profile(
        type=ProfileType.VLESS,
        remarks="FI Updated",
        server="1.1.1.1",
        server_port=443,
        password="u1",
    ).with_link_key()
    p3 = Profile(
        type=ProfileType.SOCKS,
        remarks="NL",
        server="3.3.3.3",
        server_port=1080,
    ).with_link_key()
    refreshed = store.replace_subscription_profiles("sub1", [p3, p1_updated])
    by_srv = {p.server: p for p in refreshed}
    assert by_srv["1.1.1.1"].id == saved[0].id
    assert by_srv["1.1.1.1"].test_delay_millis == 42
    assert by_srv["1.1.1.1"].pinned is True
    assert by_srv["1.1.1.1"].concealed is True
    assert by_srv["1.1.1.1"].last_used_at == 12345
    assert "2.2.2.2" not in by_srv
    assert "3.3.3.3" in by_srv

    manual = store.add_manual_profiles([p2])
    assert len(manual) == 1
    assert store.count_manual_profiles() == 1
    assert len(store.list_profiles(STANDALONE_SUBSCRIPTION_ID)) == 1
    store.close()


def test_settings_and_daily_traffic_roundtrip(tmp_path):
    store = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    ui = UiSettings(language="en", mask_addresses=True)
    store.save_ui_settings(ui)
    assert store.load_ui_settings().language == "en"
    assert store.load_ui_settings().mask_addresses is True

    conn = ConnectionSettings(
        tunnel_mode=TunnelMode.MIXED,
        local_socks_port=11808,
        zapret_compat=True,
        zapret_strategy="general",
        direct_apps=("qbittorrent",),
        zapret_apps=("discord", "Discord"),
    )
    store.save_connection_settings(conn)
    loaded = store.load_connection_settings()
    assert loaded.tunnel_mode == TunnelMode.MIXED
    assert loaded.local_socks_port == 11808
    assert loaded.zapret_compat is True
    assert loaded.zapret_strategy == "general"
    assert loaded.direct_apps == ("qbittorrent",)
    assert loaded.zapret_apps == ("discord", "Discord")

    from chumpy_linux.core.app_discovery import discover_apps

    apps_dir = tmp_path / "apps"
    apps_dir.mkdir()
    (apps_dir / "discord.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Discord\nExec=env WAYLAND=1 flatpak run --branch=stable com.discordapp.Discord %u\n",
        encoding="utf-8",
    )
    (apps_dir / "wrapped.desktop").write_text(
        '[Desktop Entry]\nType=Application\nName=WrappedApp\nExec=sh -c "firefox --new-window"\n',
        encoding="utf-8",
    )
    rows = discover_apps(("qbittorrent", "Firefox"), ("com.discordapp.Discord",), desktop_dirs=[apps_dir])
    disc = next(r for r in rows if r["process"] == "com.discordapp.Discord")
    assert disc["bypassVpn"] is True
    assert disc["useZapret"] is True
    ff = next(r for r in rows if r["process"] == "firefox")
    assert ff["bypassVpn"] is True
    assert ff["useZapret"] is False
    qb = next(r for r in rows if r["process"] == "qbittorrent")
    assert qb["bypassVpn"] is True
    assert qb["useZapret"] is False
    assert discover_apps((), (), desktop_dirs=[]) == [] or all(r["running"] for r in discover_apps((), (), desktop_dirs=[]))

    from chumpy_linux.core.wayland import autostart_desktop_path, is_autostart_enabled, set_autostart_enabled

    auto_dir = tmp_path / "autostart"
    assert is_autostart_enabled(auto_dir) is False
    assert set_autostart_enabled(True, minimized=True, config_dir=auto_dir) is True
    assert is_autostart_enabled(auto_dir) is True
    assert "--minimized" in autostart_desktop_path(auto_dir).read_text(encoding="utf-8")
    assert set_autostart_enabled(False, config_dir=auto_dir) is False
    assert is_autostart_enabled(auto_dir) is False

    days = store.record_daily_traffic(rx_delta=1000, tx_delta=250)
    assert len(days) == 7
    assert days[-1].rx == 1000
    assert days[-1].tx == 250
    store.close()
