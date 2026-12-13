"""Tests for Material 3 theme engine, flag/sticker splitter, and full QML UI loading."""

import os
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
        # Exercise responsive tiling widths, all tabs, and all settings categories cleanly.
        win.setWidth(960)
        app.processEvents()
        for tab in (0, 1, 2):
            win.setProperty("selectedTab", tab)
            app.processEvents()
        win.setProperty("settingsOpen", True)
        for cat in (0, 1, 2):
            win.setProperty("selectedCategory", cat)
            app.processEvents()
        win.setProperty("settingsOpen", False)
        win.setWidth(380)
        app.processEvents()
        assert not warnings_list, f"QML warnings emitted: {warnings_list}"
    finally:
        engine.clearComponentCache()
        for obj in engine.rootObjects():
            obj.deleteLater()
        app.processEvents()
        storage.close()
