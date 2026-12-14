"""Tests for Material 3 theme engine, flag/sticker splitter, and full QML UI loading."""

import os
import time
from pathlib import Path

from PIL import Image
from PySide6 import QtCore, QtQml, QtQuickControls2, QtWidgets

from chumpy_linux.core.models import Accent, Profile, ProfileType, ThemeMode, TunnelMode, UiSettings
from chumpy_linux.core.storage import ChumpyStorage
from chumpy_linux.gui.bridge import ChumpyBridge
from chumpy_linux.gui.flags import country_code_to_flag, split_leading_flag_and_stickers
from chumpy_linux.gui.theme import build_color_scheme, extract_wallpaper_hues


def test_theme_schemes_and_wallpaper_hues(tmp_path):
    img_path = tmp_path / "wp.png"
    img = Image.new("RGB", (64, 64), (30, 140, 240))
    img.save(img_path)
    hues = extract_wallpaper_hues(img_path)
    assert len(hues) >= 1

    amoled = build_color_scheme(UiSettings(theme_mode=ThemeMode.AMOLED, accent=Accent.SKY), False, hues)
    assert amoled["background"] == "#000000"
    assert amoled["surface"] == "#000000"

    mono = build_color_scheme(UiSettings(theme_mode=ThemeMode.DARK, accent=Accent.MONO), True, [])
    assert mono["primary"].startswith("#")

    custom = build_color_scheme(
        UiSettings(theme_mode=ThemeMode.LIGHT, accent=Accent.CUSTOM, custom_accent=0xFF22AA44),
        False,
        [],
    )
    assert custom["primary"] != custom["onPrimary"]


def test_flag_and_emoji_stickers():
    assert country_code_to_flag("fi") == "🇫🇮"
    flag, stickers, title = split_leading_flag_and_stickers("🇫🇮⚡🔥 Helsinki · XHTTP", True)
    assert flag == "🇫🇮"
    assert stickers == ["⚡", "🔥"]
    assert title == "Helsinki · XHTTP"


def test_qml_main_loads_cleanly_offscreen(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["chumpy-test"])
    QtQuickControls2.QQuickStyle.setStyle("Basic")

    root_dir = Path(__file__).resolve().parent.parent
    assets_dir = root_dir / "assets"
    qml_dir = root_dir / "chumpy_linux" / "gui" / "qml"

    storage = ChumpyStorage(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    p = Profile(
        type=ProfileType.VLESS,
        remarks="🇫🇮 Helsinki",
        server="198.51.100.1",
        server_port=443,
        password="u1",
    ).with_link_key()
    storage.add_manual_profiles([p])

    bridge = ChumpyBridge(storage=storage, assets_dir=assets_dir)
    engine = QtQml.QQmlApplicationEngine()
    warnings_list: list[str] = []
    engine.warnings.connect(lambda warns: warnings_list.extend(w.toString() for w in warns))

    engine.rootContext().setContextProperty("chumpy", bridge)
    engine.rootContext().setContextProperty("assetsDirUrl", assets_dir.as_uri())
    engine.load(QtCore.QUrl.fromLocalFile(str(qml_dir / "Main.qml")))

    try:
        assert len(engine.rootObjects()) == 1, f"QML failed to load: {warnings_list}"
        real_errors = [w for w in warnings_list if "Error" in w or "ReferenceError" in w or "TypeError" in w]
        assert not real_errors, f"QML errors: {real_errors}"

        win = engine.rootObjects()[0]
        assert bridge.hasAnyProfiles is True
        bridge.setTunnelMode("MIXED")
        assert bridge.tunnelMode == "MIXED"
        bridge.setTunnelMode("PROXY")
        assert bridge.tunnelMode == "PROXY"
        # Seed multiple 5s stats samples & loss buckets so StatsPane paints area/line curves cleanly.
        base_ms = int(time.time() * 1000)
        bridge.controller.stats.reset_for_connect(base_ms)
        bridge.controller.stats.ingest_cumulative(10_000, 2_000, base_ms + 5_000)
        bridge.controller.stats.ingest_cumulative(30_000, 6_000, base_ms + 10_000)
        bridge.controller.stats.record_probe(True, base_ms + 5_000)
        bridge.controller.stats.record_probe(False, base_ms + 10_000)
        snap = bridge.statsSnapshot
        assert len(snap["losses"]) == 2
        assert snap["curLossText"] == "100%"
        assert snap["peakLossText"] == "100%"
        assert snap["lossProbes"] == 2
        assert snap["lossLost"] == 1
        bridge.stateChanged.emit()
        # Exercise responsive tiling widths, all tabs, and all settings categories cleanly.
        win.setWidth(960)
        app.processEvents()
        bar_wide = win.findChild(QtCore.QObject, "barWide")
        bar_single = win.findChild(QtCore.QObject, "barSingle")
        assert bar_wide is not None and bar_single is not None
        assert bar_wide.property("showServersTab") is False
        assert len(bar_wide.property("visibleMainTabs").toVariant()) == 2
        assert bar_single.property("showServersTab") is True
        assert len(bar_single.property("visibleMainTabs").toVariant()) == 3
        for tab in (0, 1, 2):
            win.setProperty("selectedTab", tab)
            app.processEvents()
        win.setProperty("settingsOpen", True)
        for cat in (0, 1, 2):
            win.setProperty("selectedCategory", cat)
            app.processEvents()
        win.setProperty("settingsOpen", False)
        win.setWidth(340)
        app.processEvents()

        # Exercise modal dialogs & theme variants cleanly without QML Basic-style / binding errors.
        for tm in ("LIGHT", "DARK", "AMOLED"):
            bridge.updateUiSetting("themeMode", tm)
            app.processEvents()
        for child in win.children():
            cname = type(child).__name__
            if hasattr(child, "open") and hasattr(child, "close"):
                child.open()
                app.processEvents()
                child.close()
                app.processEvents()

        assert not warnings_list, f"QML warnings emitted: {warnings_list}"
    finally:
        bridge.controller.shutdown()
        engine.clearComponentCache()
        for obj in engine.rootObjects():
            obj.deleteLater()
        app.processEvents()
        del engine
        storage.close()


def test_qml_welcome_pane_and_ipc_validation(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["chumpy-test"])
    QtQuickControls2.QQuickStyle.setStyle("Basic")
    root_dir = Path(__file__).resolve().parent.parent
    assets_dir = root_dir / "assets"
    qml_dir = root_dir / "chumpy_linux" / "gui" / "qml"

    store = ChumpyStorage(data_dir=tmp_path / "dw", config_dir=tmp_path / "cw")
    bridge = ChumpyBridge(storage=store, assets_dir=assets_dir)
    engine = QtQml.QQmlApplicationEngine()
    warnings_list: list[str] = []
    engine.warnings.connect(lambda warns: warnings_list.extend(w.toString() for w in warns))
    engine.rootContext().setContextProperty("chumpy", bridge)
    engine.rootContext().setContextProperty("assetsDirUrl", assets_dir.as_uri())
    engine.rootContext().setContextProperty("startVisible", True)
    engine.load(QtCore.QUrl.fromLocalFile(str(qml_dir / "Main.qml")))
    try:
        assert len(engine.rootObjects()) == 1
        assert bridge.hasAnyProfiles is False
        app.processEvents()
        assert bridge.handle_ipc_command({"cmd": "connect"})["ok"] is False
        assert bridge.handle_ipc_command({"cmd": "add", "value": "  "})["ok"] is False
        assert not warnings_list, f"QML warnings in WelcomePane: {warnings_list}"
    finally:
        bridge.controller.shutdown()
        engine.clearComponentCache()
        for obj in engine.rootObjects():
            obj.deleteLater()
        app.processEvents()
        del engine
        store.close()


def test_i18n_parity_and_backdrop_dim_tone_and_zero_percent(tmp_path):
    from chumpy_linux.core.models import DimTone
    from chumpy_linux.gui.i18n import STRINGS
    from chumpy_linux.gui.tray import ChumpyTray

    assert set(STRINGS["ru"].keys()) == set(STRINGS["en"].keys())

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["chumpy-test"])
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    store = ChumpyStorage(data_dir=tmp_path / "d", config_dir=tmp_path / "c")
    # Prepare fake wallpaper so backdropColors computes wallpaper contrast rules.
    img = Image.new("RGB", (32, 32), (220, 220, 220))
    wp_path = store.wallpapers_dir / "current-1.png"
    img.save(wp_path)

    bridge = ChumpyBridge(storage=store, assets_dir=assets_dir)
    # DimTone.LIGHT + wallpaper_text_dark=True => light scheme (force_dark=False -> dark text on light scrim)
    bridge.updateUiSetting("wallpaperDimTone", "LIGHT")
    bridge.updateUiSetting("wallpaperTextDark", True)
    assert bridge.backdropColors["background"] > "#DDEEFF"
    assert bridge.backdropColors["onSurface"] < "#333333"
    # DimTone.AUTO + ThemeMode.LIGHT => light scheme
    bridge.updateUiSetting("wallpaperDimTone", "AUTO")
    bridge.updateUiSetting("themeMode", "LIGHT")
    assert bridge.backdropColors["background"] > "#DDEEFF"
    assert bridge.backdropColors["onSurface"] < "#333333"

    # Zero-percent wallpaper settings survive persistence and bridge export.
    bridge.updateUiSetting("wallpaperDim", 0.0)
    bridge.updateUiSetting("wallpaperDimScreens", 0.0)
    bridge.updateUiSetting("wallpaperBlur", 0.0)
    assert bridge.uiSettings["wallpaperDim"] == 0.0
    assert bridge.uiSettings["wallpaperDimScreens"] == 0.0
    assert bridge.uiSettings["wallpaperBlur"] == 0.0

    # Tray rebuilds do not leak child QMenu objects.
    tray = ChumpyTray(assets_dir / "icon.svg")
    for idx in range(6):
        tray.update_state("UP" if idx % 2 else "DOWN", "TUN", f"S{idx}", "#6FACED", [], "ru")
    submenus = [c for c in tray._menu.children() if isinstance(c, QtWidgets.QMenu)]
    assert len(submenus) <= 1

    # saveCustomRouting preserves geodata_revision increment & custom flags; importGeodataFile returns bool.
    assert bridge.importGeodataFile("geosite", str(tmp_path / "missing.dat")) is False
    assert bridge.importGeodataFile("geosite", str(assets_dir / "geo" / "geosite.dat")) is True
    bridge.saveCustomRouting({"enabled": True, "blockedText": "ads.com", "customGeosite": True})
    assert bridge.connSettings["customRouting"]["customGeosite"] is True

    bridge.setAppSplitMode("firefox", ["firefox"], True, False)
    assert bridge.connSettings["directAppsCount"] == 1
    assert bridge.connSettings["zapretAppsCount"] == 0
    bridge.setAppSplitMode("firefox", ["firefox"], True, True)
    assert bridge.connSettings["directAppsCount"] == 0
    assert bridge.connSettings["zapretAppsCount"] == 1
    bridge.setAppSplitMode("firefox", ["firefox"], False, False)
    assert bridge.connSettings["directAppsCount"] == 0
    assert bridge.connSettings["zapretAppsCount"] == 0

    bridge.controller.shutdown()
    store.close()

