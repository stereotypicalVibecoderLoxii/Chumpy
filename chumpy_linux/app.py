"""Main Qt 6 / QML Wayland entry point for Chumpy Linux."""

from __future__ import annotations

import json
import os
import signal
import socket
import sys
import threading
from pathlib import Path

from PySide6 import QtCore, QtGui, QtQml, QtQuickControls2, QtWidgets

from chumpy_linux import APP_ID, APP_NAME
from chumpy_linux.cli import send_gui_command
from chumpy_linux.core.storage import ChumpyStorage
from chumpy_linux.core.wayland import gui_ipc_socket_path
from chumpy_linux.gui.bridge import ChumpyBridge
from chumpy_linux.gui.tray import ChumpyTray


def _start_gui_ipc_server(bridge: ChumpyBridge) -> threading.Event:
    sock_path = gui_ipc_socket_path()
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    sock_path.unlink(missing_ok=True)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    os.chmod(sock_path, 0o600)
    srv.listen(8)
    srv.settimeout(0.4)
    stop_evt = threading.Event()

    def _serve() -> None:
        try:
            while not stop_evt.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                try:
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    if data:
                        req = json.loads(data.decode("utf-8"))
                        holder: dict = {}
                        done = threading.Event()

                        def _dispatch() -> None:
                            try:
                                holder["resp"] = bridge.handle_ipc_command(req)
                            except Exception as exc:
                                holder["resp"] = {"ok": False, "error": str(exc)}
                            finally:
                                done.set()

                        QtCore.QTimer.singleShot(0, bridge, _dispatch)
                        done.wait(timeout=5.0)
                        resp = holder.get("resp", {"ok": False, "error": "Timeout"})
                        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                except Exception:
                    pass
                finally:
                    conn.close()
        finally:
            srv.close()
            sock_path.unlink(missing_ok=True)

    threading.Thread(target=_serve, daemon=True).start()
    return stop_evt


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    minimized = "--minimized" in args
    deeplink = next((a for a in args if a.startswith("chumpy://")), None)

    # Single-instance check: forward deep-link or raise existing window.
    if send_gui_command({"cmd": "status"}, timeout=0.6) is not None:
        if deeplink:
            send_gui_command({"cmd": "add", "value": deeplink})
        else:
            send_gui_command({"cmd": "show"})
        return 0

    # Native Wayland when available.
    if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "wayland"

    QtQuickControls2.QQuickStyle.setStyle("Basic")
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("ChumpyXray")
    app.setDesktopFileName(APP_ID)
    app.setQuitOnLastWindowClosed(False)

    root_dir = Path(__file__).resolve().parent.parent
    assets_dir = root_dir / "assets"
    if not assets_dir.is_dir():
        assets_dir = Path(__file__).resolve().parent.parent.parent / "assets"

    # Load bundled Inter and Mozilla Twemoji fonts.
    for font_file in (assets_dir / "fonts" / "inter_variable.ttf", assets_dir / "fonts" / "twemoji.ttf"):
        if font_file.is_file():
            QtGui.QFontDatabase.addApplicationFont(str(font_file))
    app.setFont(QtGui.QFont("Inter", 10))

    icon_path = assets_dir / "icon.svg"
    if icon_path.is_file():
        app.setWindowIcon(QtGui.QIcon(str(icon_path)))

    storage = ChumpyStorage()
    bridge = ChumpyBridge(storage=storage, assets_dir=assets_dir)

    tray = ChumpyTray(icon_path=icon_path, parent=app)

    def _sync_tray() -> None:
        u = bridge.uiSettings
        tray.set_visible(bool(u.get("showTrayIcon", True)))
        card = bridge.activeCard
        pinned = [
            {
                "id": s["id"],
                "flag": s["flag"],
                "title": s["title"],
                "selected": s["selected"],
            }
            for s in bridge.serversModel
            if s.get("pinned")
        ]
        tray.update_state(
            state=bridge.tunnelState,
            mode=bridge.tunnelMode,
            server=card.get("title", ""),
            accent_hex=bridge.colors.get("primary", "#6FACED"),
            pinned_servers=pinned,
            lang=u.get("language", "ru"),
        )

    bridge.stateChanged.connect(_sync_tray)
    bridge.dataChanged.connect(_sync_tray)
    bridge.settingsChanged.connect(_sync_tray)
    _sync_tray()

    tray.toggle_connect_requested.connect(bridge.toggleConnection)
    tray.mode_requested.connect(bridge.setTunnelMode)
    tray.select_server_requested.connect(bridge.selectProfile)

    engine = QtQml.QQmlApplicationEngine()
    engine.rootContext().setContextProperty("chumpy", bridge)
    engine.rootContext().setContextProperty("assetsDirUrl", assets_dir.as_uri())

    qml_dir = Path(__file__).resolve().parent / "gui" / "qml"
    if not qml_dir.is_dir():
        qml_dir = root_dir / "gui" / "qml"
    engine.load(QtCore.QUrl.fromLocalFile(str(qml_dir / "Main.qml")))
    if not engine.rootObjects():
        return 1

    window = engine.rootObjects()[0]

    def _toggle_window() -> None:
        if window.isVisible():
            window.hide()
        else:
            window.show()
            window.raise_()
            window.requestActivate()

    def _raise_window() -> None:
        window.show()
        window.raise_()
        window.requestActivate()

    tray.toggle_window_requested.connect(_toggle_window)
    bridge.windowRaiseRequested.connect(_raise_window)

    def _quit_app() -> None:
        bridge.controller.disconnect()
        app.quit()

    tray.quit_requested.connect(_quit_app)
    app.aboutToQuit.connect(lambda: bridge.controller.disconnect())

    if minimized or storage.load_ui_settings().start_minimized:
        window.hide()

    if deeplink:
        QtCore.QTimer.singleShot(350, lambda: bridge.addSubscriptionOrImport(deeplink))

    stop_ipc = _start_gui_ipc_server(bridge)
    signal.signal(signal.SIGINT, lambda *_: _quit_app())
    signal.signal(signal.SIGTERM, lambda *_: _quit_app())

    try:
        return app.exec()
    finally:
        stop_ipc.set()
        storage.close()


if __name__ == "__main__":
    sys.exit(main())
