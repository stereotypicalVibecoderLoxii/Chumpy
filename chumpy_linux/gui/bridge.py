"""Qt6 / QML bridge connecting ChumpyStorage, SubscriptionService, and TunnelController to QML."""

from __future__ import annotations

import gzip
import hashlib
import os
import shutil
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PySide6 import QtCore, QtGui, QtWidgets

from chumpy_linux import __version__
from chumpy_linux.core.controller import TunnelController
from chumpy_linux.core.geodata import (
    MAX_SOURCE_BYTES,
    USER_GEOIP_FILE,
    USER_GEOSITE_FILE,
    ensure_bundled_assets,
    read_categories,
)
from chumpy_linux.core.models import (
    STANDALONE_SUBSCRIPTION_ID,
    Accent,
    CustomRouteStage,
    CustomRouting,
    DimTone,
    FlagStyle,
    Profile,
    ProfileType,
    RoutingMode,
    ServersSort,
    SpoofMode,
    ThemeMode,
    TunnelMode,
    TunnelState,
    UiSettings,
)
from chumpy_linux.core.spoof import random_hwid, random_user_id
from chumpy_linux.core.storage import ChumpyStorage
from chumpy_linux.core.subscription_service import (
    SubscriptionService,
    download_file,
    parse_chumpy_deeplink,
)
from chumpy_linux.core.latency import measure_profiles_batch
from chumpy_linux.core.app_discovery import discover_apps
from chumpy_linux.core.daemon import resolve_xray_binary
from chumpy_linux.core.xray_stats import BUCKET_MS, WINDOW_MS
from chumpy_linux.core.wayland import (
    copy_to_clipboard,
    decode_qr_from_image,
    detect_zapret_running,
    generate_qr_png,
    is_autostart_enabled,
    read_clipboard,
    scan_qr_from_screen,
    set_autostart_enabled,
)
from .flags import split_leading_flag_and_stickers
from .i18n import STRINGS
from .theme import build_color_scheme, extract_wallpaper_hues


def format_bytes(num: int) -> str:
    val = float(max(0, num))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{int(num)} B"


def _local_path_from_url(url_or_path: str) -> Path:
    if url_or_path.startswith("file://"):
        return Path(unquote(urlsplit(url_or_path).path))
    return Path(url_or_path)


class ChumpyBridge(QtCore.QObject):
    """Reactive QML view-model driving all screens, settings, tray, and IPC."""

    stateChanged = QtCore.Signal()
    dataChanged = QtCore.Signal()
    settingsChanged = QtCore.Signal()
    splitAppsChanged = QtCore.Signal()
    toastRequested = QtCore.Signal(str, bool)
    importSucceeded = QtCore.Signal()
    qrGenerated = QtCore.Signal(str, str)
    geodataCategoriesReady = QtCore.Signal(list, list, str)
    navigateTabRequested = QtCore.Signal(int)
    windowRaiseRequested = QtCore.Signal()
    quitRequested = QtCore.Signal()

    _internalRefresh = QtCore.Signal()
    _mainCallback = QtCore.Signal(object)

    def __init__(
        self,
        storage: ChumpyStorage,
        assets_dir: Path,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.storage = storage
        self.assets_dir = assets_dir
        self.bundled_geo_dir = assets_dir / "geo"
        self.sub_service = SubscriptionService(storage)

        self._ui = storage.load_ui_settings()
        if not self._ui.happ_user_id or not self._ui.happ_hwid:
            self._ui = replace(
                self._ui,
                happ_user_id=self._ui.happ_user_id or random_user_id(),
                happ_hwid=self._ui.happ_hwid or random_hwid(),
            )
            storage.save_ui_settings(self._ui)
        self._conn = storage.load_connection_settings()
        self._search_query = ""
        self._reveal_concealed = False
        self._is_updating = False
        self._is_pinging = False
        self._logs_open = False
        self._logs_fetching = False
        self._cached_logs = ""
        self._busy_error = ""
        self._rainbow_hue = 0.0
        self._tick_count = 0
        self._zapret_running = detect_zapret_running()
        self._zapret_checking = False
        self._split_apps: list[dict] = []
        self._split_apps_loading = False
        self._split_apps_dirty = False
        self._auto_refresh_attempted: set[str] = set()
        self._wallpaper_path: Path | None = self._find_wallpaper_file()
        self._wallpaper_hues: list[float] = extract_wallpaper_hues(self._wallpaper_path)
        self._loaded_custom_fonts: dict[str, str] = {}
        self._font_ids: list[int] = []
        self._ensure_bundled_fonts()
        self._register_custom_fonts()

        self._internalRefresh.connect(self._on_internal_refresh, QtCore.Qt.ConnectionType.QueuedConnection)
        self._mainCallback.connect(self._run_on_main, QtCore.Qt.ConnectionType.QueuedConnection)
        self.controller = TunnelController(
            storage=storage,
            bundled_assets_dir=self.bundled_geo_dir,
            on_state_change=lambda: self._internalRefresh.emit(),
        )
        self._ensure_valid_selection()

        # 1-second UI tick for uptime and live graphs while UP.
        self._ui_timer = QtCore.QTimer(self)
        self._ui_timer.setInterval(1000)
        self._ui_timer.timeout.connect(self._on_tick)
        self._ui_timer.start()

        # Rainbow accent clock (30 FPS smooth step when active).
        self._rainbow_timer = QtCore.QTimer(self)
        self._rainbow_timer.setInterval(33)
        self._rainbow_timer.timeout.connect(self._on_rainbow_tick)
        if self._ui.accent == Accent.RAINBOW:
            self._rainbow_timer.start()

        # Auto-refresh subscriptions on startup / every 15m check.
        self._auto_refresh_timer = QtCore.QTimer(self)
        self._auto_refresh_timer.setInterval(15 * 60 * 1000)
        self._auto_refresh_timer.timeout.connect(self._auto_refresh_due)
        self._auto_refresh_timer.start()
        QtCore.QTimer.singleShot(2500, self._auto_refresh_due)

    # ------------------------------------------------------------------ Helpers

    @QtCore.Slot(object)
    def _run_on_main(self, fn) -> None:
        if callable(fn):
            fn()

    def _post_to_main(self, fn) -> None:
        if QtCore.QThread.currentThread() is self.thread():
            fn()
        else:
            self._mainCallback.emit(fn)

    def _on_internal_refresh(self) -> None:
        self.stateChanged.emit()
        self.dataChanged.emit()

    def _on_tick(self) -> None:
        self._tick_count += 1
        if self._tick_count % 5 == 0 and not self._zapret_checking:
            self._zapret_checking = True

            def _check_zapret() -> None:
                try:
                    running = detect_zapret_running()
                except Exception:
                    running = False

                def _finish() -> None:
                    self._zapret_checking = False
                    if running != self._zapret_running:
                        self._zapret_running = running
                        self.settingsChanged.emit()

                self._post_to_main(_finish)

            threading.Thread(target=_check_zapret, daemon=True).start()

        if self.controller.state == TunnelState.UP:
            if self._logs_open:
                self.refreshCoreLogs()
            self.stateChanged.emit()

    def _on_rainbow_tick(self) -> None:
        if self._ui.accent == Accent.RAINBOW:
            self._rainbow_hue = (self._rainbow_hue + 1.0) % 360.0
            self.settingsChanged.emit()
        else:
            self._rainbow_timer.stop()

    def _find_wallpaper_file(self) -> Path | None:
        for p in sorted(self.storage.wallpapers_dir.glob("current*")):
            if p.is_file():
                return p
        return None

    def _ensure_bundled_fonts(self) -> None:
        installed = set(QtGui.QFontDatabase.families())
        fonts_dir = self.assets_dir / "fonts"
        for fname, fam in (("inter_variable.ttf", "Inter"), ("twemoji.ttf", "Twemoji")):
            if fam not in installed:
                fpath = fonts_dir / fname
                if fpath.is_file():
                    QtGui.QFontDatabase.addApplicationFont(str(fpath))

    def _register_custom_fonts(self) -> None:
        for fid in self._font_ids:
            QtGui.QFontDatabase.removeApplicationFont(fid)
        self._font_ids.clear()
        self._loaded_custom_fonts.clear()
        for f in sorted(self.storage.fonts_dir.iterdir()):
            if f.suffix.lower() in (".ttf", ".otf") and f.is_file():
                fid = QtGui.QFontDatabase.addApplicationFont(str(f))
                if fid >= 0:
                    self._font_ids.append(fid)
                    fams = QtGui.QFontDatabase.applicationFontFamilies(fid)
                    if fams:
                        self._loaded_custom_fonts[f.stem] = fams[0]

    def pinnedServersForTray(self) -> list[dict]:
        """Return pinned servers across active subscription independent of search filter."""
        sel_sub = self._conn.selected_subscription_id
        if not sel_sub:
            return []
        profs = sorted(
            (p for p in self.storage.list_profiles(sel_sub) if p.pinned and not p.concealed),
            key=lambda p: p.order,
        )
        out: list[dict] = []
        for p in profs:
            raw_label = p.display_label(self._ui.mask_addresses) or (
                "•••" if self._ui.mask_addresses else p.server
            )
            flag, _stickers, clean = split_leading_flag_and_stickers(
                raw_label, self._ui.emoji_stickers
            )
            out.append(
                {
                    "id": p.id,
                    "flag": flag or "",
                    "title": clean,
                    "selected": p.id == self._conn.selected_profile_id,
                }
            )
        return out

    def _system_dark(self) -> bool:
        try:
            scheme = QtGui.QGuiApplication.styleHints().colorScheme()
            if scheme == QtCore.Qt.ColorScheme.Dark:
                return True
            if scheme == QtCore.Qt.ColorScheme.Light:
                return False
        except Exception:
            pass
        return True

    def _ensure_valid_selection(self) -> None:
        subs = self.storage.list_subscriptions()
        manual_cnt = self.storage.count_manual_profiles()
        sub_ids = {s.id for s in subs}
        sel_sub = self._conn.selected_subscription_id
        if sel_sub not in sub_ids and not (
            sel_sub == STANDALONE_SUBSCRIPTION_ID and manual_cnt > 0
        ):
            if subs:
                sel_sub = subs[0].id
            elif manual_cnt > 0:
                sel_sub = STANDALONE_SUBSCRIPTION_ID
            else:
                sel_sub = None
        profiles = self.storage.list_profiles(sel_sub) if sel_sub else []
        sel_prof = self._conn.selected_profile_id
        if not any(p.id == sel_prof for p in profiles):
            visible = [p for p in profiles if not p.concealed]
            sel_prof = visible[0].id if visible else (profiles[0].id if profiles else None)
        if sel_sub != self._conn.selected_subscription_id or sel_prof != self._conn.selected_profile_id:
            self._conn = replace(
                self._conn,
                selected_subscription_id=sel_sub,
                selected_profile_id=sel_prof,
            )
            self.storage.save_connection_settings(self._conn)

    # ------------------------------------------------------------------ Properties

    @QtCore.Property(str, notify=stateChanged)
    def tunnelState(self) -> str:
        return self.controller.state.value

    @QtCore.Property(str, notify=settingsChanged)
    def tunnelMode(self) -> str:
        return self._conn.tunnel_mode.value

    @QtCore.Property(str, notify=stateChanged)
    def tunnelError(self) -> str:
        return self.controller.error or ""

    @QtCore.Property(str, notify=stateChanged)
    def uptimeText(self) -> str:
        if self.controller.state != TunnelState.UP or not self.controller.stats.connected_at_ms:
            return "0:00:00"
        sec = max(0, (int(time.time() * 1000) - self.controller.stats.connected_at_ms) // 1000)
        return f"{sec // 3600}:{(sec % 3600) // 60:02d}:{sec % 60:02d}"

    @QtCore.Property(int, notify=stateChanged)
    def livePingMs(self) -> int:
        return self.controller.live_ping_ms if self.controller.live_ping_ms is not None else -1

    @QtCore.Property(float, notify=stateChanged)
    def recentLossPercent(self) -> float:
        val = self.controller.stats.recent_loss_percent()
        return round(val, 1) if val is not None else -1.0

    @QtCore.Property(int, notify=stateChanged)
    def activeSocksPort(self) -> int:
        return self.controller.active_socks_port or self._conn.local_socks_port

    @QtCore.Property(int, notify=stateChanged)
    def activeHttpPort(self) -> int:
        return self.controller.active_http_port or self._conn.local_http_port

    @QtCore.Property(str, constant=True)
    def appVersion(self) -> str:
        return __version__

    @QtCore.Property(str, constant=True)
    def coreVersion(self) -> str:
        return self.controller.core_version()

    @QtCore.Property(str, notify=stateChanged)
    def coreLogs(self) -> str:
        if self.controller._daemon_sock is None:
            return self.controller._local_runner.logs.text()
        return self._cached_logs

    @QtCore.Slot(bool)
    def setLogsOpen(self, is_open: bool) -> None:
        self._logs_open = bool(is_open)
        if is_open:
            self.refreshCoreLogs()

    @QtCore.Slot()
    def refreshCoreLogs(self) -> None:
        if self.controller._daemon_sock is None:
            txt = self.controller._local_runner.logs.text()
            if txt != self._cached_logs:
                self._cached_logs = txt
                self.stateChanged.emit()
            return
        if self._logs_fetching:
            return
        self._logs_fetching = True

        def _worker() -> None:
            try:
                txt = self.controller.logs_text()
            except Exception:
                txt = ""

            def _apply() -> None:
                self._logs_fetching = False
                if txt != self._cached_logs:
                    self._cached_logs = txt
                    self.stateChanged.emit()

            self._post_to_main(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot()
    def requestQuit(self) -> None:
        self.quitRequested.emit()

    @QtCore.Property(bool, notify=dataChanged)
    def hasAnyProfiles(self) -> bool:
        return bool(self.storage.list_subscriptions()) or self.storage.count_manual_profiles() > 0

    @QtCore.Property(bool, notify=dataChanged)
    def isUpdating(self) -> bool:
        return self._is_updating

    @QtCore.Property(bool, notify=dataChanged)
    def isPinging(self) -> bool:
        return self._is_pinging

    @QtCore.Property(str, notify=dataChanged)
    def busyError(self) -> str:
        return self._busy_error

    @QtCore.Property(str, notify=dataChanged)
    def selectedSubscriptionId(self) -> str:
        return self._conn.selected_subscription_id or ""

    @QtCore.Property(str, notify=dataChanged)
    def selectedProfileId(self) -> str:
        return self._conn.selected_profile_id or ""

    @QtCore.Property("QVariantMap", notify=dataChanged)
    def activeCard(self) -> dict:
        prof = (
            self.storage.get_profile(self._conn.selected_profile_id)
            if self._conn.selected_profile_id
            else None
        )
        if prof is None:
            return {"hasProfile": False, "title": "", "subscription": "", "flag": "", "stickers": []}
        sub_name = ""
        sub_expired = False
        if prof.subscription_id:
            sub = self.storage.get_subscription(prof.subscription_id)
            if sub:
                sub_name = sub.name
                sub_expired = sub.expire_epoch_seconds > 0 and sub.expire_epoch_seconds < int(time.time())
        else:
            sub_name = STRINGS[self._lang()]["standalone_name"]

        label = prof.display_label(self._ui.mask_addresses) or (
            "•••" if self._ui.mask_addresses else prof.server
        )
        flag, stickers, clean = split_leading_flag_and_stickers(label, self._ui.emoji_stickers)
        return {
            "hasProfile": True,
            "id": prof.id,
            "title": clean,
            "subscription": sub_name,
            "expired": sub_expired,
            "flag": flag or "",
            "stickers": stickers,
            "type": prof.type.value,
        }

    @QtCore.Property("QVariantList", notify=dataChanged)
    def subscriptionsModel(self) -> list[dict]:
        subs = self.storage.list_subscriptions()
        manual_cnt = self.storage.count_manual_profiles()
        now = int(time.time())
        rows: list[dict] = []

        if manual_cnt > 0:
            rows.append(
                {
                    "id": STANDALONE_SUBSCRIPTION_ID,
                    "name": STRINGS[self._lang()]["standalone_name"],
                    "url": "",
                    "isStandalone": True,
                    "selected": self._conn.selected_subscription_id == STANDALONE_SUBSCRIPTION_ID,
                    "pinned": False,
                    "autoUpdate": False,
                    "trafficText": "",
                    "trafficFraction": -1.0,
                    "daysText": "",
                    "expired": False,
                    "logoUrl": "",
                    "supportUrl": "",
                    "webPageUrl": "",
                    "announcement": "",
                    "lastError": "",
                    "count": manual_cnt,
                }
            )

        for s in subs:
            used = max(0, s.upload_bytes + s.download_bytes)
            if s.total_bytes > 0:
                t_text = f"{format_bytes(used)} / {format_bytes(s.total_bytes)}"
                frac = min(1.0, used / s.total_bytes)
            elif used > 0:
                t_text = f"{format_bytes(used)} · {STRINGS[self._lang()]['subscription_unlimited']}"
                frac = -1.0
            else:
                t_text = ""
                frac = -1.0

            expired = False
            days_text = ""
            if s.expire_epoch_seconds > 0:
                rem = s.expire_epoch_seconds - now
                if rem <= 0:
                    expired = True
                    days_text = STRINGS[self._lang()]["subscription_expired"]
                elif rem < 86400:
                    hrs = max(1, rem // 3600)
                    days_text = f"{hrs} ч" if self._lang() == "ru" else f"{hrs}h left"
                else:
                    days = rem // 86400
                    days_text = f"{days} д" if self._lang() == "ru" else f"{days}d"
            elif s.total_bytes > 0:
                days_text = STRINGS[self._lang()]["subscription_infinite"]

            logo_url = (
                Path(s.logo_path).as_uri()
                if s.logo_path and Path(s.logo_path).is_file()
                else ""
            )
            profs = self.storage.list_profiles(s.id)
            rows.append(
                {
                    "id": s.id,
                    "name": s.name or s.url,
                    "url": s.url,
                    "isStandalone": False,
                    "selected": self._conn.selected_subscription_id == s.id,
                    "pinned": s.pinned,
                    "autoUpdate": s.auto_update,
                    "trafficText": t_text,
                    "trafficFraction": frac,
                    "daysText": days_text,
                    "expired": expired,
                    "logoUrl": logo_url,
                    "supportUrl": s.support_url or "",
                    "webPageUrl": s.web_page_url or "",
                    "announcement": s.announcement or "",
                    "lastError": s.last_error or "",
                    "count": len(profs),
                }
            )
        return rows

    @QtCore.Property("QVariantMap", notify=dataChanged)
    def selectedSubscriptionInfo(self) -> dict:
        for s in self.subscriptionsModel:
            if s["id"] == self._conn.selected_subscription_id:
                return s
        return self.subscriptionsModel[0] if self.subscriptionsModel else {}

    @QtCore.Property("QVariantList", notify=dataChanged)
    def serversModel(self) -> list[dict]:
        sel_sub = self._conn.selected_subscription_id
        if not sel_sub:
            return []
        all_profs = self.storage.list_profiles(sel_sub)
        visible = [p for p in all_profs if self._reveal_concealed or not p.concealed]

        q = self._search_query.strip().lower()
        if q:
            visible = [
                p
                for p in visible
                if q in p.remarks.lower()
                or (not self._ui.mask_addresses and q in p.server.lower())
                or q in p.type.value.lower()
            ]

        sort_mode = self._conn.servers_sort
        if sort_mode == ServersSort.NAME:
            visible.sort(key=lambda p: (not p.pinned, p.display_label(False).lower(), p.order))
        elif sort_mode == ServersSort.PING:
            visible.sort(
                key=lambda p: (
                    not p.pinned,
                    10**9 if p.test_delay_millis is None else p.test_delay_millis,
                    p.order,
                )
            )
        elif sort_mode == ServersSort.LAST_USED:
            visible.sort(
                key=lambda p: (not p.pinned, -(p.last_used_at or 0), p.order)
            )
        else:
            visible.sort(key=lambda p: (not p.pinned, p.order))

        out: list[dict] = []
        for p in visible:
            raw_label = p.display_label(self._ui.mask_addresses) or (
                "•••" if self._ui.mask_addresses else p.server
            )
            flag, stickers, clean = split_leading_flag_and_stickers(
                raw_label, self._ui.emoji_stickers
            )
            endpoint = (
                "•••"
                if self._ui.mask_addresses
                else (
                    f"{len(p.balancer_member_keys)} · {p.balancer_strategy}"
                    if p.type == ProfileType.BALANCER
                    else f"{p.server}:{p.server_port}"
                )
            )
            out.append(
                {
                    "id": p.id,
                    "title": clean,
                    "endpoint": endpoint,
                    "type": p.type.value,
                    "flag": flag or "",
                    "stickers": stickers,
                    "pingMs": p.test_delay_millis if p.test_delay_millis is not None else -1,
                    "pinned": p.pinned,
                    "concealed": p.concealed,
                    "selected": p.id == self._conn.selected_profile_id,
                    "isStandalone": p.subscription_id is None,
                    "hasSourceLink": bool(p.source_link),
                    "sourceLink": p.source_link or "",
                }
            )
        return out

    @QtCore.Property(int, notify=dataChanged)
    def concealedCount(self) -> int:
        sel_sub = self._conn.selected_subscription_id
        if not sel_sub:
            return 0
        return sum(1 for p in self.storage.list_profiles(sel_sub) if p.concealed)

    @QtCore.Property(bool, notify=dataChanged)
    def revealConcealed(self) -> bool:
        return self._reveal_concealed

    @QtCore.Property(str, notify=dataChanged)
    def searchQuery(self) -> str:
        return self._search_query

    @QtCore.Property(str, notify=settingsChanged)
    def serversSort(self) -> str:
        return self._conn.servers_sort.value

    @QtCore.Property("QVariantMap", notify=stateChanged)
    def statsSnapshot(self) -> dict:
        days = self.storage.load_daily_traffic()
        week_names = (
            ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
            if self._lang() == "ru"
            else ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        )
        week_rows = []
        week_total = 0
        for d in days:
            ts = d.epoch_day * 86400
            wd = time.gmtime(ts).tm_wday
            tot = d.rx + d.tx
            week_total += tot
            week_rows.append(
                {
                    "label": week_names[wd],
                    "rx": d.rx,
                    "tx": d.tx,
                    "total": tot,
                    "totalText": format_bytes(tot),
                }
            )

        samples = [
            {"ts": s.timestamp_ms, "rx": s.rx_bps, "tx": s.tx_bps}
            for s in self.controller.stats.traffic_samples()
        ]
        losses = [
            {"ts": b.timestamp_ms, "sent": b.sent, "lost": b.lost, "pct": b.loss_percent}
            for b in self.controller.stats.loss_buckets()
        ]
        peak_bps = max((max(s["rx"], s["tx"]) for s in samples), default=0.0)
        cur_rx = self.controller.stats.last_rx_bps if samples else 0.0
        cur_tx = self.controller.stats.last_tx_bps if samples else 0.0
        cur_loss = losses[-1]["pct"] if losses else 0.0
        peak_loss = max((b["pct"] for b in losses), default=0.0)
        loss_probes = sum(b["sent"] for b in losses)
        loss_lost = sum(b["lost"] for b in losses)
        frozen = (
            time.strftime("%H:%M", time.localtime(self.controller.stats.frozen_at_ms / 1000.0))
            if self.controller.stats.frozen_at_ms
            else ""
        )
        return {
            "week": week_rows,
            "weekTotalText": format_bytes(week_total),
            "samples": samples,
            "losses": losses,
            "windowMs": WINDOW_MS,
            "bucketMs": BUCKET_MS,
            "nowMs": int(time.time() * 1000),
            "frozenAtMs": self.controller.stats.frozen_at_ms or 0,
            "peakText": f"{format_bytes(int(peak_bps))}/s",
            "rxSpeedText": f"{format_bytes(int(cur_rx))}/s",
            "txSpeedText": f"{format_bytes(int(cur_tx))}/s",
            "curLoss": cur_loss,
            "curLossText": f"{round(cur_loss)}%",
            "peakLossText": f"{round(peak_loss)}%",
            "lossProbes": loss_probes,
            "lossLost": loss_lost,
            "sessionRxText": format_bytes(self.controller.stats.session_rx),
            "sessionTxText": format_bytes(self.controller.stats.session_tx),
            "frozenAtText": frozen,
        }

    # ------------------------------------------------------------------ Theme & Settings Properties

    def _lang(self) -> str:
        return "en" if self._ui.language == "en" else "ru"

    @QtCore.Property("QVariantMap", notify=settingsChanged)
    def strings(self) -> dict:
        return STRINGS[self._lang()]

    @QtCore.Property("QVariantMap", notify=settingsChanged)
    def colors(self) -> dict:
        return build_color_scheme(
            self._ui,
            system_dark=self._system_dark(),
            wallpaper_hues=self._wallpaper_hues,
            rainbow_hue=self._rainbow_hue,
        )

    @QtCore.Property("QVariantMap", notify=settingsChanged)
    def backdropColors(self) -> dict:
        has_wp = self._wallpaper_path is not None
        if not has_wp:
            return self.colors
        use_dark_scrim = (
            self._ui.wallpaper_dim_tone == DimTone.DARK
            or (self._ui.wallpaper_dim_tone == DimTone.AUTO and self.darkTheme)
        )
        force_dark = False if self._ui.wallpaper_text_dark else use_dark_scrim
        return build_color_scheme(
            self._ui,
            system_dark=self._system_dark(),
            wallpaper_hues=self._wallpaper_hues,
            rainbow_hue=self._rainbow_hue,
            force_dark=force_dark,
        )

    @QtCore.Property(bool, notify=settingsChanged)
    def darkTheme(self) -> bool:
        if self._ui.theme_mode == ThemeMode.SYSTEM:
            return self._system_dark()
        return self._ui.theme_mode != ThemeMode.LIGHT

    @QtCore.Property(str, notify=settingsChanged)
    def wallpaperUrl(self) -> str:
        return self._wallpaper_path.as_uri() if self._wallpaper_path else ""

    @QtCore.Property("QVariantList", notify=settingsChanged)
    def wallpaperHues(self) -> list[float]:
        return list(self._wallpaper_hues)

    @QtCore.Property(str, notify=settingsChanged)
    def activeFontFamily(self) -> str:
        if self._ui.font_id == "inter":
            return "Inter"
        if self._ui.font_id == "system":
            return ""
        return self._loaded_custom_fonts.get(self._ui.font_id, "Inter")

    @QtCore.Property("QVariantList", notify=settingsChanged)
    def fontsModel(self) -> list[dict]:
        items = [
            {"id": "inter", "name": "Inter", "family": "Inter", "removable": False},
            {
                "id": "system",
                "name": "Системный" if self._lang() == "ru" else "System",
                "family": "",
                "removable": False,
            },
        ]
        for fid, fam in self._loaded_custom_fonts.items():
            items.append({"id": fid, "name": fam, "family": fam, "removable": True})
        return items

    @QtCore.Property("QVariantMap", notify=settingsChanged)
    def uiSettings(self) -> dict:
        u = self._ui
        return {
            "language": u.language,
            "themeMode": u.theme_mode.value,
            "accent": u.accent.value,
            "customAccentHex": f"#{u.custom_accent & 0xFFFFFF:06X}",
            "slowAnimations": u.slow_animations,
            "simpleTransitions": u.simple_transitions,
            "grayscaleOffline": u.grayscale_offline,
            "maskAddresses": u.mask_addresses,
            "fontId": u.font_id,
            "flagStyle": u.flag_style.value,
            "emojiStickers": u.emoji_stickers,
            "wallpaperDim": u.wallpaper_dim,
            "wallpaperDimScreens": u.wallpaper_dim_screens,
            "wallpaperBlur": u.wallpaper_blur,
            "wallpaperDimTone": u.wallpaper_dim_tone.value,
            "wallpaperTextDark": u.wallpaper_text_dark,
            "wallpaperPageZoom": u.wallpaper_page_zoom,
            "surfaceOpacity": u.surface_opacity,
            "navigationBarBlur": u.navigation_bar_blur,
            "navigationBarBlurIntensity": u.navigation_bar_blur_intensity,
            "classicNavigationBar": u.classic_navigation_bar,
            "compactLayout": u.compact_layout,
            "wallpaperOffsetX": u.wallpaper_offset_x,
            "wallpaperOffsetY": u.wallpaper_offset_y,
            "wallpaperUserScale": u.wallpaper_user_scale,
            "spoofMode": u.spoof_mode.value,
            "happAppVersion": u.happ_app_version or "4.11.2",
            "incyAppVersion": u.incy_app_version or "4.0.1",
            "happOs": u.happ_os,
            "happOsVersion": u.happ_os_version,
            "happDeviceModel": u.happ_device_model,
            "happLocale": u.happ_locale,
            "happUserId": u.happ_user_id,
            "happHwid": u.happ_hwid,
            "happSendHwid": u.happ_send_hwid,
            "showTrayIcon": u.show_tray_icon,
            "startMinimized": u.start_minimized,
            "autostartEnabled": is_autostart_enabled(),
        }

    @QtCore.Property("QVariantMap", notify=settingsChanged)
    def connSettings(self) -> dict:
        c = self._conn
        sel_prof = (
            self.storage.get_profile(c.selected_profile_id)
            if c.selected_profile_id
            else None
        )
        sub_routing_available = bool(sel_prof and sel_prof.routing_rules.strip())
        if self._split_apps:
            direct_cnt = sum(1 for r in self._split_apps if r.get("bypassVpn") and not r.get("useZapret"))
            zapret_cnt = sum(1 for r in self._split_apps if r.get("bypassVpn") and r.get("useZapret"))
        else:
            direct_cnt = len({a.lower() for a in c.direct_apps})
            zapret_cnt = len({a.lower() for a in c.zapret_apps})
        return {
            "tunnelMode": c.tunnel_mode.value,
            "routingMode": c.routing_mode.value,
            "subscriptionRoutingAvailable": sub_routing_available,
            "delayTestUrl": c.delay_test_url,
            "autoReconnect": c.auto_reconnect,
            "bypassLan": c.bypass_lan,
            "zapretCompat": c.zapret_compat,
            "directAppsCount": direct_cnt,
            "zapretAppsCount": zapret_cnt,
            "zapretRunning": self._zapret_running,
            "randomLocalPort": c.random_local_port,
            "localSocksPort": c.local_socks_port,
            "localHttpPort": c.local_http_port,
            "setSystemProxy": c.set_system_proxy,
            "customRouting": {
                "enabled": c.custom_routing.enabled,
                "entryCount": c.custom_routing.entry_count,
                "blockedText": "\n".join(c.custom_routing.blocked),
                "directText": "\n".join(c.custom_routing.direct),
                "proxyText": "\n".join(c.custom_routing.proxy),
                "customGeosite": c.custom_routing.custom_geosite,
                "customGeoip": c.custom_routing.custom_geoip,
                "geositeUrl": c.custom_routing.geosite_url,
                "geoipUrl": c.custom_routing.geoip_url,
                "stageOrder": [s.value for s in c.custom_routing.stage_order],
            },
        }

    @QtCore.Property("QVariantList", notify=splitAppsChanged)
    def splitAppsModel(self) -> list[dict]:
        return self._split_apps

    # ------------------------------------------------------------------ Actions / Slots

    @QtCore.Slot()
    def connectTunnel(self) -> None:
        self.controller.connect()

    @QtCore.Slot()
    def disconnectTunnel(self) -> None:
        self.controller.disconnect()

    @QtCore.Slot()
    def toggleConnection(self) -> None:
        if self.controller.state in (TunnelState.UP, TunnelState.CONNECTING):
            self.controller.disconnect()
        else:
            self.controller.connect()

    @QtCore.Slot(str)
    def setTunnelMode(self, mode_str: str) -> None:
        try:
            mode = TunnelMode(mode_str.upper())
        except Exception:
            return
        if mode == self._conn.tunnel_mode:
            return
        was_up = self.controller.state == TunnelState.UP
        self._conn = replace(self._conn, tunnel_mode=mode)
        self.storage.save_connection_settings(self._conn)
        self.settingsChanged.emit()
        self.stateChanged.emit()
        if was_up:
            # Seamless restart into new mode.
            self.controller.connect()

    @QtCore.Slot()
    def refreshLivePing(self) -> None:
        threading.Thread(target=self.controller.refresh_live_ping, daemon=True).start()

    @QtCore.Slot(str)
    def selectSubscription(self, sub_id: str) -> None:
        profiles = self.storage.list_profiles(sub_id)
        visible = [p for p in profiles if not p.concealed]
        first_id = visible[0].id if visible else (profiles[0].id if profiles else None)
        self._reveal_concealed = False
        self._conn = replace(
            self._conn,
            selected_subscription_id=sub_id,
            selected_profile_id=first_id,
        )
        self.storage.save_connection_settings(self._conn)
        self.dataChanged.emit()
        self.settingsChanged.emit()

    @QtCore.Slot(str)
    def selectProfile(self, profile_id: str) -> None:
        prof = self.storage.get_profile(profile_id)
        if prof is None:
            return
        sub_id = prof.subscription_id or STANDALONE_SUBSCRIPTION_ID
        self._conn = replace(
            self._conn,
            selected_subscription_id=sub_id,
            selected_profile_id=profile_id,
        )
        self.storage.save_connection_settings(self._conn)
        self.dataChanged.emit()
        self.settingsChanged.emit()
        if self.controller.state == TunnelState.UP:
            self.controller.connect(prof)

    @QtCore.Slot(str)
    def stepServer(self, direction: str) -> None:
        rows = self.serversModel
        if not rows:
            return
        cur_idx = next(
            (i for i, r in enumerate(rows) if r["id"] == self._conn.selected_profile_id),
            0,
        )
        nxt = (cur_idx + (1 if direction == "next" else -1)) % len(rows)
        self.selectProfile(rows[nxt]["id"])

    @QtCore.Slot(str)
    def addSubscriptionOrImport(self, raw_text: str) -> None:
        text = raw_text.strip()
        if not text:
            return
        deeplink = parse_chumpy_deeplink(text)
        if deeplink:
            text = deeplink

        if self._is_updating:
            return
        self._is_updating = True
        self._busy_error = ""
        lang = self._lang()
        self.dataChanged.emit()

        def _worker() -> None:
            socks = (
                self.controller.active_socks_port
                if self.controller.state == TunnelState.UP
                else None
            )
            try:
                if text.lower().startswith(("http://", "https://")) and "\n" not in text:
                    sub = self.sub_service.add_subscription(text, socks_port=socks)
                    profs = self.storage.list_profiles(sub.id)
                    new_sub_id = sub.id
                    new_prof_id = profs[0].id if profs else None
                else:
                    added = self.sub_service.import_text(text)
                    if not added:
                        raise ValueError("Новых конфигов не найдено" if lang == "ru" else "No new configs found")
                    new_sub_id = STANDALONE_SUBSCRIPTION_ID
                    new_prof_id = added[0].id

                def _on_ok() -> None:
                    self._conn = replace(
                        self._conn,
                        selected_subscription_id=new_sub_id,
                        selected_profile_id=new_prof_id or self._conn.selected_profile_id,
                    )
                    self.storage.save_connection_settings(self._conn)
                    self._is_updating = False
                    self._ensure_valid_selection()
                    self.importSucceeded.emit()
                    self.dataChanged.emit()
                    self.settingsChanged.emit()

                self._post_to_main(_on_ok)
            except Exception as exc:
                err_msg = str(exc)

                def _on_err() -> None:
                    self._busy_error = err_msg
                    self._is_updating = False
                    self._ensure_valid_selection()
                    self.toastRequested.emit(err_msg, True)
                    self.dataChanged.emit()

                self._post_to_main(_on_err)

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot()
    def refreshActiveSubscription(self) -> None:
        sub_id = self._conn.selected_subscription_id
        if not sub_id or sub_id == STANDALONE_SUBSCRIPTION_ID or self._is_updating:
            return
        self._is_updating = True
        self._busy_error = ""
        self.dataChanged.emit()

        def _worker() -> None:
            socks = (
                self.controller.active_socks_port
                if self.controller.state == TunnelState.UP
                else None
            )
            try:
                self.sub_service.refresh_subscription(sub_id, socks_port=socks)

                def _on_ok() -> None:
                    self._is_updating = False
                    self._ensure_valid_selection()
                    self.dataChanged.emit()
                    self.settingsChanged.emit()

                self._post_to_main(_on_ok)
            except Exception as exc:
                err_msg = str(exc)

                def _on_err() -> None:
                    self._busy_error = err_msg
                    self._is_updating = False
                    self._ensure_valid_selection()
                    self.toastRequested.emit(err_msg, True)
                    self.dataChanged.emit()

                self._post_to_main(_on_err)

        threading.Thread(target=_worker, daemon=True).start()

    def _auto_refresh_due(self) -> None:
        if self._is_updating:
            return
        now_ms = int(time.time() * 1000)
        due_ids: list[str] = []
        for sub in self.storage.list_subscriptions():
            if not sub.auto_update or sub.id in self._auto_refresh_attempted:
                continue
            hours = sub.update_interval_hours or 24
            if now_ms - sub.last_update_success >= hours * 3600 * 1000:
                due_ids.append(sub.id)
                self._auto_refresh_attempted.add(sub.id)
        if not due_ids:
            self._auto_refresh_attempted.clear()
            return
        threading.Thread(target=self._refresh_quiet_batch, args=(due_ids,), daemon=True).start()

    def _refresh_quiet_batch(self, sub_ids: list[str]) -> None:
        for sid in sub_ids:
            socks = (
                self.controller.active_socks_port
                if self.controller.state == TunnelState.UP
                else None
            )
            try:
                self.sub_service.refresh_subscription(sid, socks_port=socks)
                self._internalRefresh.emit()
            except Exception:
                pass

    @QtCore.Slot(str)
    def deleteSubscription(self, sub_id: str) -> None:
        if sub_id == STANDALONE_SUBSCRIPTION_ID:
            for p in self.storage.list_profiles(STANDALONE_SUBSCRIPTION_ID, include_hidden=True):
                self.storage.delete_profile(p.id)
        else:
            self.storage.delete_subscription(sub_id)
        self._ensure_valid_selection()
        self.dataChanged.emit()
        self.settingsChanged.emit()

    @QtCore.Slot(str)
    def toggleSubscriptionPinned(self, sub_id: str) -> None:
        sub = self.storage.get_subscription(sub_id)
        if sub:
            self.storage.upsert_subscription(replace(sub, pinned=not sub.pinned))
            self.dataChanged.emit()

    @QtCore.Slot(str)
    def toggleSubscriptionAutoUpdate(self, sub_id: str) -> None:
        sub = self.storage.get_subscription(sub_id)
        if sub:
            self.storage.upsert_subscription(replace(sub, auto_update=not sub.auto_update))
            self.dataChanged.emit()

    @QtCore.Slot()
    def pingAllServers(self) -> None:
        sub_id = self._conn.selected_subscription_id
        if not sub_id or self._is_pinging:
            return
        profs = [p for p in self.storage.list_profiles(sub_id) if not p.concealed]
        if not profs:
            return
        delay_url = self._conn.delay_test_url
        self._is_pinging = True
        self.dataChanged.emit()

        def _worker() -> None:
            try:
                xray = resolve_xray_binary()
                results = measure_profiles_batch(
                    profs,
                    xray_bin=xray,
                    runtime_assets=self.storage.xray_assets_dir,
                    bundled_assets=self.bundled_geo_dir,
                    test_url=delay_url,
                    resolver=self.storage.resolve_balancer_members,
                )
                now_ms = int(time.time() * 1000)
                for pid, ms in results.items():
                    self.storage.update_profile_state(
                        pid, test_delay_millis=ms, last_test_at=now_ms
                    )
                err_msg = ""
            except Exception as exc:
                err_msg = str(exc)

            def _done() -> None:
                self._is_pinging = False
                if err_msg:
                    self.toastRequested.emit(err_msg, True)
                self.dataChanged.emit()
                self.stateChanged.emit()

            self._post_to_main(_done)

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot(str)
    def pingServer(self, profile_id: str) -> None:
        prof = self.storage.get_profile(profile_id)
        if prof is None:
            return
        delay_url = self._conn.delay_test_url

        def _worker() -> None:
            try:
                xray = resolve_xray_binary()
                res = measure_profiles_batch(
                    [prof],
                    xray_bin=xray,
                    runtime_assets=self.storage.xray_assets_dir,
                    bundled_assets=self.bundled_geo_dir,
                    test_url=delay_url,
                    resolver=self.storage.resolve_balancer_members,
                )
                self.storage.update_profile_state(
                    prof.id,
                    test_delay_millis=res.get(prof.id),
                    last_test_at=int(time.time() * 1000),
                )
            except Exception as exc:
                err = str(exc)
                self._post_to_main(lambda: self.toastRequested.emit(err, True))
            finally:
                self._internalRefresh.emit()

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot(str)
    def toggleProfilePinned(self, profile_id: str) -> None:
        p = self.storage.get_profile(profile_id)
        if p:
            self.storage.update_profile_state(profile_id, pinned=not p.pinned)
            self.dataChanged.emit()

    @QtCore.Slot(str)
    def toggleProfileConcealed(self, profile_id: str) -> None:
        p = self.storage.get_profile(profile_id)
        if p:
            self.storage.update_profile_state(profile_id, concealed=not p.concealed)
            self.dataChanged.emit()

    @QtCore.Slot(str)
    def deleteProfile(self, profile_id: str) -> None:
        self.storage.delete_profile(profile_id)
        self._ensure_valid_selection()
        self.dataChanged.emit()

    @QtCore.Slot(str)
    def setServersSort(self, sort_str: str) -> None:
        try:
            s = ServersSort(sort_str)
        except Exception:
            return
        self._conn = replace(self._conn, servers_sort=s)
        self.storage.save_connection_settings(self._conn)
        self.settingsChanged.emit()
        self.dataChanged.emit()

    @QtCore.Slot(str)
    def setSearchQuery(self, q: str) -> None:
        self._search_query = q
        self.dataChanged.emit()

    @QtCore.Slot(bool)
    def setRevealConcealed(self, reveal: bool) -> None:
        self._reveal_concealed = reveal
        self.dataChanged.emit()

    # ------------------------------------------------------------------ Clipboard, Files, QR

    @QtCore.Slot(result=str)
    def readClipboardText(self) -> str:
        cb = QtGui.QGuiApplication.clipboard()
        txt = cb.text() if cb else ""
        return txt or read_clipboard()

    @QtCore.Slot(str)
    def copyText(self, text: str) -> None:
        cb = QtGui.QGuiApplication.clipboard()
        if cb:
            cb.setText(text)
        copy_to_clipboard(text)
        self.toastRequested.emit("Скопировано" if self._lang() == "ru" else "Copied", False)

    @QtCore.Slot(str)
    def importFromFile(self, file_url: str) -> None:
        try:
            path = _local_path_from_url(file_url)
            text = path.read_text(encoding="utf-8", errors="replace")
            self.addSubscriptionOrImport(text)
        except Exception as exc:
            self.toastRequested.emit(str(exc), True)

    @QtCore.Slot()
    def scanQrFromScreen(self) -> None:
        def _worker() -> None:
            text = scan_qr_from_screen()
            if not text:
                self.toastRequested.emit(
                    "QR-код на экране не найден" if self._lang() == "ru" else "No QR code found on screen",
                    True,
                )
                return
            self._import_scanned_qr(text)

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot(str)
    def scanQrFromFile(self, file_url: str) -> None:
        path = _local_path_from_url(file_url)
        lang = self._lang()

        def _worker() -> None:
            text = decode_qr_from_image(path)
            if not text:
                msg = "QR-код не найден в файле" if lang == "ru" else "No QR code found in image"
                self._post_to_main(lambda: self.toastRequested.emit(msg, True))
                return
            self._import_scanned_qr(text)

        threading.Thread(target=_worker, daemon=True).start()

    def _import_scanned_qr(self, text: str) -> None:
        QtCore.QMetaObject.invokeMethod(
            self,
            "_importQrMainThread",
            QtCore.Qt.ConnectionType.QueuedConnection,
            QtCore.Q_ARG(str, text),
        )

    @QtCore.Slot(str)
    def _importQrMainThread(self, text: str) -> None:
        self.addSubscriptionOrImport(text)

    @QtCore.Slot(str)
    def generateProfileQr(self, profile_id: str) -> None:
        p = self.storage.get_profile(profile_id)
        if p and p.source_link:
            out = self.storage.data_dir / "qr-preview.png"
            generate_qr_png(p.source_link, out)
            self.qrGenerated.emit(p.display_label(False), out.as_uri() + f"?t={int(time.time()*1000)}")

    @QtCore.Slot(str)
    def openUrl(self, url: str) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    # ------------------------------------------------------------------ Settings updates

    @QtCore.Slot(str, "QVariant")
    def updateUiSetting(self, key: str, value) -> None:
        if key == "autostartEnabled":
            set_autostart_enabled(bool(value), minimized=self._ui.start_minimized)
            self.settingsChanged.emit()
            return
        u = self._ui
        mapping = {
            "language": lambda v: replace(u, language=str(v)),
            "themeMode": lambda v: replace(u, theme_mode=ThemeMode(str(v))),
            "accent": lambda v: replace(u, accent=Accent(str(v))),
            "slowAnimations": lambda v: replace(u, slow_animations=bool(v)),
            "simpleTransitions": lambda v: replace(u, simple_transitions=bool(v)),
            "grayscaleOffline": lambda v: replace(u, grayscale_offline=bool(v)),
            "maskAddresses": lambda v: replace(u, mask_addresses=bool(v)),
            "fontId": lambda v: replace(u, font_id=str(v)),
            "flagStyle": lambda v: replace(u, flag_style=FlagStyle(str(v))),
            "emojiStickers": lambda v: replace(u, emoji_stickers=bool(v)),
            "wallpaperDim": lambda v: replace(u, wallpaper_dim=float(v)),
            "wallpaperDimScreens": lambda v: replace(u, wallpaper_dim_screens=float(v)),
            "wallpaperBlur": lambda v: replace(u, wallpaper_blur=float(v)),
            "wallpaperDimTone": lambda v: replace(u, wallpaper_dim_tone=DimTone(str(v))),
            "wallpaperTextDark": lambda v: replace(u, wallpaper_text_dark=bool(v)),
            "wallpaperPageZoom": lambda v: replace(u, wallpaper_page_zoom=bool(v)),
            "surfaceOpacity": lambda v: replace(u, surface_opacity=max(0.3, min(1.0, float(v)))),
            "navigationBarBlur": lambda v: replace(u, navigation_bar_blur=bool(v)),
            "navigationBarBlurIntensity": lambda v: replace(u, navigation_bar_blur_intensity=float(v)),
            "classicNavigationBar": lambda v: replace(u, classic_navigation_bar=None if v is None else bool(v)),
            "compactLayout": lambda v: replace(u, compact_layout=None if v is None else bool(v)),
            "wallpaperOffsetX": lambda v: replace(u, wallpaper_offset_x=float(v)),
            "wallpaperOffsetY": lambda v: replace(u, wallpaper_offset_y=float(v)),
            "wallpaperUserScale": lambda v: replace(u, wallpaper_user_scale=float(v)),
            "spoofMode": lambda v: replace(u, spoof_mode=SpoofMode(str(v))),
            "happAppVersion": lambda v: replace(u, happ_app_version=str(v)),
            "incyAppVersion": lambda v: replace(u, incy_app_version=str(v)),
            "happOs": lambda v: replace(u, happ_os=str(v)),
            "happOsVersion": lambda v: replace(u, happ_os_version=str(v)),
            "happDeviceModel": lambda v: replace(u, happ_device_model=str(v)),
            "happLocale": lambda v: replace(u, happ_locale=str(v)),
            "happUserId": lambda v: replace(u, happ_user_id=str(v)),
            "happHwid": lambda v: replace(u, happ_hwid=str(v)),
            "happSendHwid": lambda v: replace(u, happ_send_hwid=bool(v)),
            "showTrayIcon": lambda v: replace(u, show_tray_icon=bool(v)),
            "startMinimized": lambda v: replace(u, start_minimized=bool(v)),
        }
        fn = mapping.get(key)
        if fn is None:
            return
        try:
            self._ui = fn(value)
        except (ValueError, TypeError):
            return
        self.storage.save_ui_settings(self._ui)
        if key == "startMinimized" and is_autostart_enabled():
            set_autostart_enabled(True, minimized=self._ui.start_minimized)
        if self._ui.accent == Accent.RAINBOW and not self._rainbow_timer.isActive():
            self._rainbow_timer.start()
        elif self._ui.accent != Accent.RAINBOW and self._rainbow_timer.isActive():
            self._rainbow_timer.stop()
        self.settingsChanged.emit()
        if key in ("maskAddresses", "emojiStickers", "flagStyle", "language"):
            self.dataChanged.emit()
        if key == "language":
            self.stateChanged.emit()

    @QtCore.Slot(str)
    def setCustomAccentHex(self, hex_str: str) -> None:
        cleaned = hex_str.strip().lstrip("#")
        if len(cleaned) != 6:
            return
        try:
            argb = 0xFF000000 | int(cleaned, 16)
        except ValueError:
            return
        self._ui = replace(self._ui, accent=Accent.CUSTOM, custom_accent=argb)
        self.storage.save_ui_settings(self._ui)
        self.settingsChanged.emit()

    @QtCore.Slot()
    def regenerateSpoofIdentity(self) -> None:
        self._ui = replace(
            self._ui, happ_user_id=random_user_id(), happ_hwid=random_hwid()
        )
        self.storage.save_ui_settings(self._ui)
        self.settingsChanged.emit()

    @QtCore.Slot(str, "QVariant")
    def updateConnSetting(self, key: str, value) -> None:
        c = self._conn
        try:
            if key == "routingMode":
                self._conn = replace(
                    c,
                    routing_mode=RoutingMode(str(value)),
                    custom_routing=replace(c.custom_routing, enabled=False),
                )
            elif key == "bypassLan":
                self._conn = replace(c, bypass_lan=bool(value))
            elif key == "zapretCompat":
                self._conn = replace(c, zapret_compat=bool(value))
            elif key == "autoReconnect":
                self._conn = replace(c, auto_reconnect=bool(value))
            elif key == "randomLocalPort":
                self._conn = replace(c, random_local_port=bool(value))
            elif key == "localSocksPort":
                p = int(value)
                if 1024 <= p <= 65535:
                    self._conn = replace(c, local_socks_port=p)
            elif key == "localHttpPort":
                p = int(value)
                if 1024 <= p <= 65535:
                    self._conn = replace(c, local_http_port=p)
            elif key == "setSystemProxy":
                self._conn = replace(c, set_system_proxy=bool(value))
            elif key == "delayTestUrl":
                u = str(value).strip()
                if u:
                    self._conn = replace(c, delay_test_url=u)
        except (ValueError, TypeError):
            return
        self.storage.save_connection_settings(self._conn)
        self.settingsChanged.emit()

    def _recompute_split_app_flags(self, rows: list[dict]) -> list[dict]:
        direct_low = {a.lower() for a in self._conn.direct_apps}
        zapret_low = {a.lower() for a in self._conn.zapret_apps}
        out: list[dict] = []
        for row in rows:
            row_aliases = [str(a).lower() for a in (row.get("aliases") or [row.get("process", "")])]
            out.append(
                {
                    **row,
                    "bypassVpn": any(a in direct_low or a in zapret_low for a in row_aliases),
                    "useZapret": any(a in zapret_low for a in row_aliases),
                }
            )
        return out

    @QtCore.Slot()
    def refreshSplitApps(self) -> None:
        if self._split_apps_loading:
            self._split_apps_dirty = True
            return
        self._split_apps_loading = True
        self._split_apps_dirty = False
        direct = self._conn.direct_apps
        zapret = self._conn.zapret_apps
        lang = self._lang()

        def _worker() -> None:
            try:
                rows = discover_apps(direct, zapret, lang=lang)
            except Exception:
                rows = []

            def _apply() -> None:
                self._split_apps_loading = False
                # Re-sync flags against the latest self._conn in case toggles changed mid-scan.
                self._split_apps = self._recompute_split_app_flags(rows)
                self.splitAppsChanged.emit()
                self.settingsChanged.emit()
                if self._split_apps_dirty:
                    self._split_apps_dirty = False
                    self.refreshSplitApps()

            self._post_to_main(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot(str, "QVariant", bool, bool)
    def setAppSplitMode(self, proc_key: str, aliases, bypass_vpn: bool, use_zapret: bool) -> None:
        if hasattr(aliases, "toVariant"):
            aliases = aliases.toVariant()
        raw_aliases = aliases if isinstance(aliases, (list, tuple)) else []
        tokens = list(dict.fromkeys(str(t).strip() for t in (proc_key, *raw_aliases) if t is not None and str(t).strip()))
        if not tokens:
            return
        tok_low = {t.lower() for t in tokens}
        new_direct = [a for a in self._conn.direct_apps if a.lower() not in tok_low]
        new_zapret = [a for a in self._conn.zapret_apps if a.lower() not in tok_low]
        if bypass_vpn:
            target_list = new_zapret if use_zapret else new_direct
            existing_low = {a.lower() for a in target_list}
            for t in tokens:
                if t.lower() not in existing_low:
                    target_list.append(t)
                    existing_low.add(t.lower())
        self._conn = replace(
            self._conn,
            direct_apps=tuple(new_direct),
            zapret_apps=tuple(new_zapret),
        )
        self.storage.save_connection_settings(self._conn)
        self._split_apps = self._recompute_split_app_flags(self._split_apps)
        self.splitAppsChanged.emit()
        self.settingsChanged.emit()

    @QtCore.Slot(str, bool)
    def addManualSplitApp(self, proc_name: str, use_zapret: bool = False) -> None:
        cleaned = proc_name.strip()
        if not cleaned:
            return
        low = cleaned.lower()
        if not any(
            low in {str(a).lower() for a in (r.get("aliases") or [r.get("process", "")])}
            for r in self._split_apps
        ):
            self._split_apps.insert(
                0,
                {
                    "id": cleaned,
                    "title": cleaned,
                    "process": cleaned,
                    "aliases": [cleaned],
                    "running": False,
                    "bypassVpn": True,
                    "useZapret": bool(use_zapret),
                },
            )
        self.setAppSplitMode(cleaned, [cleaned], True, use_zapret)
        self.refreshSplitApps()

    # ------------------------------------------------------------------ Wallpapers & Fonts

    @QtCore.Slot(str)
    def pickWallpaper(self, file_url: str) -> None:
        try:
            src = _local_path_from_url(file_url)
            if not src.is_file() or src.stat().st_size > 40 * 1024 * 1024:
                raise ValueError("Invalid wallpaper file")
            for old in self.storage.wallpapers_dir.glob("current*"):
                old.unlink(missing_ok=True)
            dst = self.storage.wallpapers_dir / f"current-{int(time.time())}{src.suffix.lower() or '.png'}"
            shutil.copy2(src, dst)
            self._wallpaper_path = dst
            self._wallpaper_hues = extract_wallpaper_hues(dst)
            self._ui = replace(
                self._ui, wallpaper_offset_x=0.0, wallpaper_offset_y=0.0, wallpaper_user_scale=1.0
            )
            self.storage.save_ui_settings(self._ui)
            self.settingsChanged.emit()
        except Exception as exc:
            self.toastRequested.emit(str(exc), True)

    @QtCore.Slot()
    def clearWallpaper(self) -> None:
        for old in self.storage.wallpapers_dir.glob("current*"):
            old.unlink(missing_ok=True)
        self._wallpaper_path = None
        self._wallpaper_hues = []
        if self._ui.accent.from_wallpaper:
            self._ui = replace(self._ui, accent=Accent.SKY)
        self.storage.save_ui_settings(self._ui)
        self.settingsChanged.emit()

    @QtCore.Slot(str)
    def importFont(self, file_url: str) -> None:
        try:
            src = _local_path_from_url(file_url)
            if src.suffix.lower() not in (".ttf", ".otf") or src.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("Font must be TTF or OTF under 20 MiB")
            dst = self.storage.fonts_dir / f"{uuid.uuid4().hex[:8]}-{src.name}"
            shutil.copy2(src, dst)
            self._register_custom_fonts()
            if dst.stem in self._loaded_custom_fonts:
                self._ui = replace(self._ui, font_id=dst.stem)
                self.storage.save_ui_settings(self._ui)
            self.settingsChanged.emit()
        except Exception as exc:
            self.toastRequested.emit(str(exc), True)

    @QtCore.Slot(str)
    def deleteFont(self, font_id: str) -> None:
        for f in self.storage.fonts_dir.glob(f"{font_id}.*"):
            f.unlink(missing_ok=True)
        self._register_custom_fonts()
        if self._ui.font_id == font_id:
            self._ui = replace(self._ui, font_id="inter")
            self.storage.save_ui_settings(self._ui)
        self.settingsChanged.emit()

    # ------------------------------------------------------------------ Custom Routing & Geodata

    @QtCore.Slot("QVariantMap")
    def saveCustomRouting(self, payload: dict) -> None:
        def _lines(raw: str) -> tuple[str, ...]:
            return tuple(line.strip() for line in raw.splitlines() if line.strip())

        stages = tuple(
            CustomRouteStage(str(s)) for s in (payload.get("stageOrder") or ["BLOCKED", "DIRECT", "PROXY"])
        )
        cr = replace(
            self._conn.custom_routing,
            enabled=bool(payload.get("enabled", False)),
            blocked=_lines(str(payload.get("blockedText", ""))),
            direct=_lines(str(payload.get("directText", ""))),
            proxy=_lines(str(payload.get("proxyText", ""))),
            custom_geosite=bool(payload.get("customGeosite", self._conn.custom_routing.custom_geosite)),
            custom_geoip=bool(payload.get("customGeoip", self._conn.custom_routing.custom_geoip)),
            geodata_revision=self._conn.custom_routing.geodata_revision + 1,
            geosite_url=str(payload.get("geositeUrl", "")).strip(),
            geoip_url=str(payload.get("geoipUrl", "")).strip(),
            stage_order=stages,
        )
        self._conn = replace(self._conn, custom_routing=cr)
        self.storage.save_connection_settings(self._conn)
        self.settingsChanged.emit()

    @QtCore.Slot(str, str, bool, bool)
    def loadGeodataCategories(
        self, geosite_url: str, geoip_url: str, custom_geosite: bool, custom_geoip: bool
    ) -> None:
        socks = (
            self.controller.active_socks_port
            if self.controller.state == TunnelState.UP
            else None
        )

        def _fetch_catalog(url: str) -> Path:
            h = hashlib.sha256(url.encode()).hexdigest()
            cat = self.storage.xray_assets_dir / f"catalog-{h}.dat"
            if cat.is_file() and cat.stat().st_size > 0:
                try:
                    read_categories(cat, MAX_SOURCE_BYTES)
                    return cat
                except Exception:
                    cat.unlink(missing_ok=True)
            tmp = self.storage.xray_assets_dir / f"catalog-{h}.part"
            try:
                download_file(url, tmp, socks_port=socks, max_bytes=MAX_SOURCE_BYTES)
                if url.lower().endswith(".gz"):
                    unpacked = self.storage.xray_assets_dir / f"catalog-{h}.unpacked"
                    with gzip.open(tmp, "rb") as gz, unpacked.open("wb") as out:
                        shutil.copyfileobj(gz, out)
                    os.replace(unpacked, tmp)
                read_categories(tmp, MAX_SOURCE_BYTES)
                os.replace(tmp, cat)
            finally:
                tmp.unlink(missing_ok=True)
            return cat

        def _worker() -> None:
            ensure_bundled_assets(self.bundled_geo_dir, self.storage.xray_assets_dir)
            err = ""
            sites: list[str] = []
            ips: list[str] = []
            try:
                site_file = (
                    self.storage.xray_assets_dir / USER_GEOSITE_FILE
                    if custom_geosite
                    else self.storage.xray_assets_dir / "geosite.dat"
                )
                if geosite_url.strip() and not custom_geosite:
                    site_file = _fetch_catalog(geosite_url.strip())
                if site_file.is_file():
                    sites = read_categories(site_file, MAX_SOURCE_BYTES)

                ip_file = (
                    self.storage.xray_assets_dir / USER_GEOIP_FILE
                    if custom_geoip
                    else self.storage.xray_assets_dir / "geoip.dat"
                )
                if geoip_url.strip() and not custom_geoip:
                    ip_file = _fetch_catalog(geoip_url.strip())
                if ip_file.is_file():
                    ips = read_categories(ip_file, MAX_SOURCE_BYTES)
            except Exception as exc:
                err = str(exc)
            self.geodataCategoriesReady.emit(sites, ips, err)

        threading.Thread(target=_worker, daemon=True).start()

    @QtCore.Slot(str, str, result=bool)
    def importGeodataFile(self, kind: str, file_url: str) -> bool:
        try:
            src = _local_path_from_url(file_url)
            cats = read_categories(src, MAX_SOURCE_BYTES)
            target_name = USER_GEOIP_FILE if kind == "geoip" else USER_GEOSITE_FILE
            shutil.copy2(src, self.storage.xray_assets_dir / target_name)
            cr = self._conn.custom_routing
            cr = replace(
                cr,
                custom_geoip=True if kind == "geoip" else cr.custom_geoip,
                custom_geosite=True if kind == "geosite" else cr.custom_geosite,
                geodata_revision=cr.geodata_revision + 1,
            )
            self._conn = replace(self._conn, custom_routing=cr)
            self.storage.save_connection_settings(self._conn)
            self.settingsChanged.emit()
            msg = (
                f"Импортировано категорий: {len(cats)}"
                if self._lang() == "ru"
                else f"Imported categories: {len(cats)}"
            )
            self.toastRequested.emit(msg, False)
            return True
        except Exception as exc:
            self.toastRequested.emit(str(exc), True)
            return False

    # ------------------------------------------------------------------ IPC Command Handler (for chumpyctl)

    def handle_ipc_command(self, req: dict) -> dict:
        cmd = req.get("cmd")
        if cmd == "status":
            card = self.activeCard
            uptime = 0
            if self.controller.state == TunnelState.UP and self.controller.stats.connected_at_ms:
                uptime = max(
                    0,
                    (int(time.time() * 1000) - self.controller.stats.connected_at_ms) // 1000,
                )
            samples = self.controller.stats.traffic_samples()
            return {
                "ok": True,
                "gui_running": True,
                "state": self.controller.state.value,
                "mode": self._conn.tunnel_mode.value,
                "server": card.get("title", ""),
                "flag": card.get("flag", ""),
                "profile_id": self._conn.selected_profile_id,
                "subscription": card.get("subscription", ""),
                "ping_ms": self.controller.live_ping_ms,
                "rx_bytes": self.controller.stats.session_rx,
                "tx_bytes": self.controller.stats.session_tx,
                "rx_bps": int(samples[-1].rx_bps) if samples else 0,
                "tx_bps": int(samples[-1].tx_bps) if samples else 0,
                "uptime_sec": uptime,
                "socks_port": self.activeSocksPort,
                "http_port": self.activeHttpPort,
            }
        if cmd == "servers":
            rows = [
                {
                    **row,
                    "name": row["title"],
                    "ping_ms": row["pingMs"] if row["pingMs"] >= 0 else None,
                }
                for row in self.serversModel
            ]
            return {"ok": True, "servers": rows}
        if cmd == "connect":
            if not self._conn.selected_profile_id or self.storage.get_profile(self._conn.selected_profile_id) is None:
                return {"ok": False, "error": "No server selected"}
            self.connectTunnel()
            return {"ok": True}
        if cmd == "disconnect":
            self.disconnectTunnel()
            return {"ok": True}
        if cmd == "toggle":
            if self.controller.state not in (TunnelState.UP, TunnelState.CONNECTING):
                if not self._conn.selected_profile_id or self.storage.get_profile(self._conn.selected_profile_id) is None:
                    return {"ok": False, "error": "No server selected"}
            self.toggleConnection()
            return {"ok": True}
        if cmd == "set_mode":
            try:
                TunnelMode(str(req.get("mode", "")).upper())
            except ValueError:
                return {"ok": False, "error": "Invalid tunnel mode"}
            self.setTunnelMode(str(req.get("mode", "TUN")))
            return {"ok": True}
        if cmd == "select_server":
            if req.get("profile_id"):
                pid = str(req["profile_id"])
                if self.storage.get_profile(pid) is None:
                    return {"ok": False, "error": f"Unknown profile: {pid}"}
                self.selectProfile(pid)
            elif req.get("step"):
                self.stepServer(str(req["step"]))
            return {"ok": True}
        if cmd == "ping":
            self.pingAllServers()
            return {"ok": True}
        if cmd == "update":
            self.refreshActiveSubscription()
            return {"ok": True}
        if cmd == "add":
            val = str(req.get("value", "")).strip()
            if not val:
                return {"ok": False, "error": "Empty import value"}
            self.addSubscriptionOrImport(val)
            return {"ok": True}
        if cmd == "show":
            self.windowRaiseRequested.emit()
            return {"ok": True}
        return {"ok": False, "error": f"Unknown command: {cmd}"}
