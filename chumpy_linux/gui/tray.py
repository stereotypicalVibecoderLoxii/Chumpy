"""Wayland StatusNotifierItem (QSystemTrayIcon) integration with dynamic Chumpy icon."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtSvg, QtWidgets


class ChumpyTray(QtCore.QObject):
    """System tray icon showing connection state, mode switcher, and pinned servers."""

    toggle_window_requested = QtCore.Signal()
    toggle_connect_requested = QtCore.Signal()
    mode_requested = QtCore.Signal(str)
    select_server_requested = QtCore.Signal(str)
    quit_requested = QtCore.Signal()

    def __init__(self, icon_path: Path, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._icon_path = icon_path
        self._tray = QtWidgets.QSystemTrayIcon(self)
        self._menu = QtWidgets.QMenu()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

        self._last_state = "DOWN"
        self._last_mode = "TUN"
        self._last_server = ""
        self._last_accent = "#6FACED"
        self._pinned: list[dict] = []
        self._lang = "ru"
        self._submenus: list[QtWidgets.QMenu] = []
        self._visible_state = False
        self._icon_key: tuple | None = None
        self._tip_key: tuple | None = None
        self._menu_key: tuple | None = None

        self.update_state("DOWN", "TUN", "", "#6FACED", [], "ru")
        if QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()
            self._visible_state = True

    def set_visible(self, visible: bool) -> None:
        should_show = visible and QtWidgets.QSystemTrayIcon.isSystemTrayAvailable()
        if should_show == self._visible_state:
            return
        self._visible_state = should_show
        if should_show:
            self._tray.show()
        else:
            self._tray.hide()

    def _on_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
            QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_window_requested.emit()

    def update_state(
        self,
        state: str,
        mode: str,
        server: str,
        accent_hex: str,
        pinned_servers: list[dict],
        lang: str,
    ) -> None:
        self._last_state = state
        self._last_mode = mode
        self._last_server = server
        self._last_accent = accent_hex
        self._pinned = pinned_servers
        self._lang = lang

        is_up = state == "UP"
        icon_key = (is_up, accent_hex if is_up else "")
        if icon_key != self._icon_key:
            self._icon_key = icon_key
            self._tray.setIcon(self._render_icon(is_up, accent_hex))

        tip_key = (state, mode, server, lang)
        if tip_key != self._tip_key:
            self._tip_key = tip_key
            st_label = (
                ("Подключено" if lang == "ru" else "Connected")
                if is_up
                else ("Отключено" if lang == "ru" else "Disconnected")
            )
            self._tray.setToolTip(
                f"Chumpy · {st_label} [{mode}]" + (f"\n{server}" if server else "")
            )

        pinned_key = tuple(
            (p.get("id"), p.get("flag"), p.get("title"), bool(p.get("selected")))
            for p in pinned_servers[:5]
        )
        menu_key = (is_up, mode, pinned_key, lang)
        if menu_key != self._menu_key:
            self._menu_key = menu_key
            self._rebuild_menu()

    def _render_icon(self, up: bool, accent_hex: str) -> QtGui.QIcon:
        size = 64
        pm = QtGui.QPixmap(size, size)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(pm)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        renderer = QtSvg.QSvgRenderer(str(self._icon_path))
        renderer.render(painter, QtCore.QRectF(4, 4, size - 8, size - 8))

        if up:
            painter.setBrush(QtGui.QColor(accent_hex))
            painter.setPen(QtGui.QPen(QtGui.QColor("#111111"), 2.5))
            painter.drawEllipse(size - 20, size - 20, 16, 16)
        painter.end()
        return QtGui.QIcon(pm)

    def _rebuild_menu(self) -> None:
        self._menu.clear()
        for old_sub in self._submenus:
            old_sub.setParent(None)
            old_sub.deleteLater()
        self._submenus.clear()
        ru = self._lang == "ru"
        up = self._last_state == "UP"

        act_show = self._menu.addAction("Показать / Скрыть Chumpy" if ru else "Show / Hide Chumpy")
        act_show.triggered.connect(self.toggle_window_requested.emit)

        act_conn = self._menu.addAction(
            ("Отключить" if ru else "Disconnect") if up else ("Подключить" if ru else "Connect")
        )
        act_conn.triggered.connect(self.toggle_connect_requested.emit)

        self._menu.addSeparator()
        mode_menu = self._menu.addMenu("Режим" if ru else "Mode")
        self._submenus.append(mode_menu)
        for m, title in (("TUN", "TUN"), ("PROXY", "Proxy"), ("MIXED", "Смешанный" if ru else "Mixed")):
            a = mode_menu.addAction(f"{'● ' if self._last_mode == m else '  '}{title}")
            a.triggered.connect(lambda _chk=False, mode_val=m: self.mode_requested.emit(mode_val))

        if self._pinned:
            self._menu.addSeparator()
            hdr = self._menu.addAction("Закреплённые" if ru else "Pinned")
            hdr.setEnabled(False)
            for p in self._pinned[:5]:
                mark = "● " if p.get("selected") else "  "
                flag = f"{p['flag']} " if p.get("flag") else ""
                label = f"{mark}{flag}{p.get('title') or ''}".rstrip()
                act = self._menu.addAction(label)
                pid = p["id"]
                act.triggered.connect(lambda _chk=False, sid=pid: self.select_server_requested.emit(sid))

        self._menu.addSeparator()
        act_quit = self._menu.addAction("Выход" if ru else "Quit")
        act_quit.triggered.connect(self.quit_requested.emit)
