"""SQLite persistence for subscriptions & profiles, plus JSON settings and daily traffic stores."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path

from .models import (
    STANDALONE_SUBSCRIPTION_ID,
    Accent,
    ConnectionSettings,
    CustomRouteStage,
    CustomRouting,
    DailyTraffic,
    DimTone,
    FlagStyle,
    Profile,
    ProfileType,
    RoutingMode,
    ServersSort,
    SpoofMode,
    Subscription,
    SubscriptionRequestSettings,
    ThemeMode,
    TunnelMode,
    UiSettings,
)
from .zapret_engine import normalize_zapret_strategy


def default_data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME", "")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "chumpy"


def default_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "chumpy"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _enum_or_default(enum_cls, raw, default):
    if raw is None:
        return default
    try:
        return enum_cls(raw)
    except Exception:
        return default


class ChumpyStorage:
    """Thread-safe SQLite + JSON storage matching upstream Chumpy persistence semantics."""

    def __init__(self, data_dir: Path | None = None, config_dir: Path | None = None) -> None:
        self.data_dir = (data_dir or default_data_dir()).resolve()
        self.config_dir = (config_dir or default_config_dir()).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "chumpy.db"
        self.ui_path = self.config_dir / "ui-settings.json"
        self.conn_path = self.config_dir / "connection-settings.json"
        self.traffic_path = self.data_dir / "daily-traffic.json"
        self.logos_dir = self.data_dir / "subscription-logos"
        self.fonts_dir = self.data_dir / "fonts"
        self.wallpapers_dir = self.data_dir / "wallpapers"
        self.xray_assets_dir = self.data_dir / "xray_assets"
        for d in (self.logos_dir, self.fonts_dir, self.wallpapers_dir, self.xray_assets_dir):
            d.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL DEFAULT 0,
                    last_update_attempt INTEGER NOT NULL DEFAULT 0,
                    last_update_success INTEGER NOT NULL DEFAULT 0,
                    update_interval_hours INTEGER,
                    auto_update INTEGER NOT NULL DEFAULT 1,
                    upload_bytes INTEGER NOT NULL DEFAULT 0,
                    download_bytes INTEGER NOT NULL DEFAULT 0,
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    expire_epoch_seconds INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    logo_path TEXT,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    support_url TEXT,
                    web_page_url TEXT,
                    announcement TEXT,
                    request_spoof_mode TEXT,
                    request_send_hwid INTEGER,
                    request_app_version TEXT,
                    request_user_agent TEXT,
                    request_user_id TEXT,
                    request_hwid TEXT,
                    request_os TEXT,
                    request_os_version TEXT,
                    request_device_model TEXT,
                    request_locale TEXT
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS profiles (
                    id TEXT PRIMARY KEY,
                    subscription_id TEXT REFERENCES subscriptions(id) ON DELETE CASCADE,
                    type TEXT NOT NULL,
                    remarks TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    source_link TEXT,
                    server TEXT NOT NULL DEFAULT '',
                    server_port INTEGER NOT NULL DEFAULT 0,
                    password TEXT NOT NULL DEFAULT '',
                    method TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',
                    network TEXT NOT NULL DEFAULT 'tcp',
                    header_type TEXT NOT NULL DEFAULT '',
                    host TEXT NOT NULL DEFAULT '',
                    path TEXT NOT NULL DEFAULT '',
                    seed TEXT NOT NULL DEFAULT '',
                    service_name TEXT NOT NULL DEFAULT '',
                    authority TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT '',
                    xhttp_extra TEXT,
                    security TEXT NOT NULL DEFAULT '',
                    sni TEXT NOT NULL DEFAULT '',
                    alpn TEXT NOT NULL DEFAULT '',
                    fingerprint TEXT NOT NULL DEFAULT '',
                    flow TEXT NOT NULL DEFAULT '',
                    allow_insecure INTEGER NOT NULL DEFAULT 0,
                    tls_trust_certificate TEXT,
                    public_key TEXT NOT NULL DEFAULT '',
                    short_id TEXT NOT NULL DEFAULT '',
                    spider_x TEXT NOT NULL DEFAULT '',
                    obfs_password TEXT NOT NULL DEFAULT '',
                    port_hopping TEXT NOT NULL DEFAULT '',
                    port_hopping_interval TEXT NOT NULL DEFAULT '',
                    hysteria_up_mbps INTEGER,
                    hysteria_down_mbps INTEGER,
                    wg_secret_key TEXT NOT NULL DEFAULT '',
                    wg_preshared_key TEXT NOT NULL DEFAULT '',
                    wg_local_address TEXT NOT NULL DEFAULT '',
                    wg_mtu INTEGER NOT NULL DEFAULT 0,
                    wg_reserved TEXT NOT NULL DEFAULT '',
                    balancer_strategy TEXT NOT NULL DEFAULT '',
                    balancer_members TEXT NOT NULL DEFAULT '',
                    routing_rules TEXT NOT NULL DEFAULT '',
                    geodata_sources TEXT NOT NULL DEFAULT '',
                    hidden INTEGER NOT NULL DEFAULT 0,
                    test_delay_millis INTEGER,
                    last_test_at INTEGER,
                    last_used_at INTEGER,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    concealed INTEGER NOT NULL DEFAULT 0,
                    link_key TEXT NOT NULL DEFAULT ''
                );
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_profiles_sub ON profiles(subscription_id);"
            )

    # ------------------------------------------------------------------ Subscriptions

    def list_subscriptions(self) -> list[Subscription]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM subscriptions ORDER BY pinned DESC, created_at ASC"
            ).fetchall()
            return [self._row_to_subscription(r) for r in rows]

    def get_subscription(self, sub_id: str) -> Subscription | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM subscriptions WHERE id = ?", (sub_id,)
            ).fetchone()
            return self._row_to_subscription(row) if row else None

    def upsert_subscription(self, sub: Subscription) -> None:
        req = sub.request_settings
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO subscriptions (
                    id, name, url, created_at, last_update_attempt, last_update_success,
                    update_interval_hours, auto_update, upload_bytes, download_bytes,
                    total_bytes, expire_epoch_seconds, last_error, logo_path, pinned,
                    support_url, web_page_url, announcement,
                    request_spoof_mode, request_send_hwid, request_app_version,
                    request_user_agent, request_user_id, request_hwid, request_os,
                    request_os_version, request_device_model, request_locale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    url=excluded.url,
                    last_update_attempt=excluded.last_update_attempt,
                    last_update_success=excluded.last_update_success,
                    update_interval_hours=excluded.update_interval_hours,
                    auto_update=excluded.auto_update,
                    upload_bytes=excluded.upload_bytes,
                    download_bytes=excluded.download_bytes,
                    total_bytes=excluded.total_bytes,
                    expire_epoch_seconds=excluded.expire_epoch_seconds,
                    last_error=excluded.last_error,
                    logo_path=excluded.logo_path,
                    pinned=excluded.pinned,
                    support_url=excluded.support_url,
                    web_page_url=excluded.web_page_url,
                    announcement=excluded.announcement,
                    request_spoof_mode=excluded.request_spoof_mode,
                    request_send_hwid=excluded.request_send_hwid,
                    request_app_version=excluded.request_app_version,
                    request_user_agent=excluded.request_user_agent,
                    request_user_id=excluded.request_user_id,
                    request_hwid=excluded.request_hwid,
                    request_os=excluded.request_os,
                    request_os_version=excluded.request_os_version,
                    request_device_model=excluded.request_device_model,
                    request_locale=excluded.request_locale
                """,
                (
                    sub.id,
                    sub.name,
                    sub.url,
                    sub.created_at,
                    sub.last_update_attempt,
                    sub.last_update_success,
                    sub.update_interval_hours,
                    1 if sub.auto_update else 0,
                    sub.upload_bytes,
                    sub.download_bytes,
                    sub.total_bytes,
                    sub.expire_epoch_seconds,
                    sub.last_error,
                    sub.logo_path,
                    1 if sub.pinned else 0,
                    sub.support_url,
                    sub.web_page_url,
                    sub.announcement,
                    req.spoof_mode.value if req.spoof_mode else None,
                    None if req.send_hwid is None else (1 if req.send_hwid else 0),
                    req.app_version,
                    req.user_agent,
                    req.user_id,
                    req.hwid,
                    req.os,
                    req.os_version,
                    req.device_model,
                    req.locale,
                ),
            )

    def delete_subscription(self, sub_id: str) -> None:
        with self._lock, self._conn:
            sub = self.get_subscription(sub_id)
            self._conn.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
            if sub and sub.logo_path:
                try:
                    Path(sub.logo_path).unlink(missing_ok=True)
                except OSError:
                    pass

    # ------------------------------------------------------------------ Profiles

    def list_profiles(
        self, subscription_id: str | None = None, include_hidden: bool = False
    ) -> list[Profile]:
        with self._lock:
            clauses = []
            params: list = []
            if subscription_id == STANDALONE_SUBSCRIPTION_ID:
                clauses.append("subscription_id IS NULL")
            elif subscription_id is not None:
                clauses.append("subscription_id = ?")
                params.append(subscription_id)
            if not include_hidden:
                clauses.append("hidden = 0")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM profiles {where} ORDER BY pinned DESC, sort_order ASC",
                params,
            ).fetchall()
            return [self._row_to_profile(r) for r in rows]

    def count_manual_profiles(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM profiles WHERE subscription_id IS NULL AND hidden = 0"
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def get_profile(self, profile_id: str) -> Profile | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM profiles WHERE id = ?", (profile_id,)
            ).fetchone()
            return self._row_to_profile(row) if row else None

    def resolve_balancer_members(self, balancer: Profile) -> list[Profile]:
        keys = balancer.balancer_member_keys
        if not keys:
            return []
        all_rows = self.list_profiles(
            subscription_id=balancer.subscription_id or STANDALONE_SUBSCRIPTION_ID,
            include_hidden=True,
        )
        by_key = {p.link_key: p for p in all_rows if p.type != ProfileType.BALANCER}
        return [by_key[k] for k in keys if k in by_key]

    def replace_subscription_profiles(
        self, subscription_id: str, new_profiles: list[Profile]
    ) -> list[Profile]:
        """Diff incoming profiles by link_key, preserving id/ping/lastUsed/pinned/concealed."""
        with self._lock, self._conn:
            existing = self.list_profiles(subscription_id=subscription_id, include_hidden=True)
            by_key: dict[str, list[Profile]] = {}
            for old in existing:
                by_key.setdefault(old.link_key or old.compute_link_key(), []).append(old)

            saved: list[Profile] = []
            for idx, raw_prof in enumerate(new_profiles):
                lkey = raw_prof.link_key or raw_prof.compute_link_key()
                bucket = by_key.get(lkey)
                prev = bucket.pop(0) if bucket else None
                merged = replace(
                    raw_prof,
                    id=prev.id if prev else str(uuid.uuid4()),
                    subscription_id=subscription_id,
                    order=idx,
                    link_key=lkey,
                    test_delay_millis=prev.test_delay_millis if prev else raw_prof.test_delay_millis,
                    last_test_at=prev.last_test_at if prev else raw_prof.last_test_at,
                    last_used_at=prev.last_used_at if prev else raw_prof.last_used_at,
                    pinned=prev.pinned if prev else raw_prof.pinned,
                    concealed=prev.concealed if prev else raw_prof.concealed,
                )
                saved.append(merged)

            self._conn.execute("DELETE FROM profiles WHERE subscription_id = ?", (subscription_id,))
            for p in saved:
                self._insert_profile_locked(p)
            return saved

    def add_manual_profiles(self, profiles: list[Profile]) -> list[Profile]:
        with self._lock, self._conn:
            existing = self.list_profiles(
                subscription_id=STANDALONE_SUBSCRIPTION_ID, include_hidden=True
            )
            existing_keys = {p.link_key or p.compute_link_key() for p in existing}
            next_order = max((p.order for p in existing), default=-1) + 1
            added: list[Profile] = []
            for raw in profiles:
                lkey = raw.link_key or raw.compute_link_key()
                if lkey in existing_keys:
                    continue
                existing_keys.add(lkey)
                prof = replace(
                    raw,
                    id=raw.id or str(uuid.uuid4()),
                    subscription_id=None,
                    order=next_order,
                    link_key=lkey,
                )
                next_order += 1
                self._insert_profile_locked(prof)
                added.append(prof)
            return added

    def delete_profile(self, profile_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))

    def update_profile_state(
        self,
        profile_id: str,
        *,
        test_delay_millis: int | None | object = ...,
        last_test_at: int | None | object = ...,
        last_used_at: int | None | object = ...,
        pinned: bool | object = ...,
        concealed: bool | object = ...,
    ) -> None:
        updates: list[str] = []
        params: list = []
        if test_delay_millis is not ...:
            updates.append("test_delay_millis = ?")
            params.append(test_delay_millis)
        if last_test_at is not ...:
            updates.append("last_test_at = ?")
            params.append(last_test_at)
        if last_used_at is not ...:
            updates.append("last_used_at = ?")
            params.append(last_used_at)
        if pinned is not ...:
            updates.append("pinned = ?")
            params.append(1 if pinned else 0)
        if concealed is not ...:
            updates.append("concealed = ?")
            params.append(1 if concealed else 0)
        if not updates:
            return
        params.append(profile_id)
        with self._lock, self._conn:
            self._conn.execute(
                f"UPDATE profiles SET {', '.join(updates)} WHERE id = ?", params
            )

    def _insert_profile_locked(self, p: Profile) -> None:
        self._conn.execute(
            """
            INSERT INTO profiles (
                id, subscription_id, type, remarks, sort_order, source_link,
                server, server_port, password, method, username,
                network, header_type, host, path, seed, service_name, authority, mode, xhttp_extra,
                security, sni, alpn, fingerprint, flow, allow_insecure, tls_trust_certificate,
                public_key, short_id, spider_x,
                obfs_password, port_hopping, port_hopping_interval, hysteria_up_mbps, hysteria_down_mbps,
                wg_secret_key, wg_preshared_key, wg_local_address, wg_mtu, wg_reserved,
                balancer_strategy, balancer_members, routing_rules, geodata_sources, hidden,
                test_delay_millis, last_test_at, last_used_at, pinned, concealed, link_key
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                p.id,
                p.subscription_id,
                p.type.value,
                p.remarks,
                p.order,
                p.source_link,
                p.server,
                p.server_port,
                p.password,
                p.method,
                p.username,
                p.network,
                p.header_type,
                p.host,
                p.path,
                p.seed,
                p.service_name,
                p.authority,
                p.mode,
                p.xhttp_extra,
                p.security,
                p.sni,
                p.alpn,
                p.fingerprint,
                p.flow,
                1 if p.allow_insecure else 0,
                p.tls_trust_certificate,
                p.public_key,
                p.short_id,
                p.spider_x,
                p.obfs_password,
                p.port_hopping,
                p.port_hopping_interval,
                p.hysteria_up_mbps,
                p.hysteria_down_mbps,
                p.wg_secret_key,
                p.wg_preshared_key,
                p.wg_local_address,
                p.wg_mtu,
                p.wg_reserved,
                p.balancer_strategy,
                p.balancer_members,
                p.routing_rules,
                p.geodata_sources,
                1 if p.hidden else 0,
                p.test_delay_millis,
                p.last_test_at,
                p.last_used_at,
                1 if p.pinned else 0,
                1 if p.concealed else 0,
                p.link_key or p.compute_link_key(),
            ),
        )

    @staticmethod
    def _row_to_subscription(r: sqlite3.Row) -> Subscription:
        req = SubscriptionRequestSettings(
            spoof_mode=_enum_or_default(SpoofMode, r["request_spoof_mode"], None),
            send_hwid=(
                None if r["request_send_hwid"] is None else bool(r["request_send_hwid"])
            ),
            app_version=r["request_app_version"],
            user_agent=r["request_user_agent"],
            user_id=r["request_user_id"],
            hwid=r["request_hwid"],
            os=r["request_os"],
            os_version=r["request_os_version"],
            device_model=r["request_device_model"],
            locale=r["request_locale"],
        )
        return Subscription(
            id=r["id"],
            name=r["name"],
            url=r["url"],
            created_at=r["created_at"],
            last_update_attempt=r["last_update_attempt"],
            last_update_success=r["last_update_success"],
            update_interval_hours=r["update_interval_hours"],
            auto_update=bool(r["auto_update"]),
            upload_bytes=r["upload_bytes"],
            download_bytes=r["download_bytes"],
            total_bytes=r["total_bytes"],
            expire_epoch_seconds=r["expire_epoch_seconds"],
            last_error=r["last_error"],
            logo_path=r["logo_path"],
            pinned=bool(r["pinned"]),
            support_url=r["support_url"],
            web_page_url=r["web_page_url"],
            announcement=r["announcement"],
            request_settings=req,
        )

    @staticmethod
    def _row_to_profile(r: sqlite3.Row) -> Profile:
        return Profile(
            id=r["id"],
            subscription_id=r["subscription_id"],
            type=ProfileType(r["type"]),
            remarks=r["remarks"],
            order=r["sort_order"],
            source_link=r["source_link"],
            server=r["server"],
            server_port=r["server_port"],
            password=r["password"],
            method=r["method"],
            username=r["username"],
            network=r["network"],
            header_type=r["header_type"],
            host=r["host"],
            path=r["path"],
            seed=r["seed"],
            service_name=r["service_name"],
            authority=r["authority"],
            mode=r["mode"],
            xhttp_extra=r["xhttp_extra"],
            security=r["security"],
            sni=r["sni"],
            alpn=r["alpn"],
            fingerprint=r["fingerprint"],
            flow=r["flow"],
            allow_insecure=bool(r["allow_insecure"]),
            tls_trust_certificate=r["tls_trust_certificate"],
            public_key=r["public_key"],
            short_id=r["short_id"],
            spider_x=r["spider_x"],
            obfs_password=r["obfs_password"],
            port_hopping=r["port_hopping"],
            port_hopping_interval=r["port_hopping_interval"],
            hysteria_up_mbps=r["hysteria_up_mbps"],
            hysteria_down_mbps=r["hysteria_down_mbps"],
            wg_secret_key=r["wg_secret_key"],
            wg_preshared_key=r["wg_preshared_key"],
            wg_local_address=r["wg_local_address"],
            wg_mtu=r["wg_mtu"],
            wg_reserved=r["wg_reserved"],
            balancer_strategy=r["balancer_strategy"],
            balancer_members=r["balancer_members"],
            routing_rules=r["routing_rules"],
            geodata_sources=r["geodata_sources"],
            hidden=bool(r["hidden"]),
            test_delay_millis=r["test_delay_millis"],
            last_test_at=r["last_test_at"],
            last_used_at=r["last_used_at"],
            pinned=bool(r["pinned"]),
            concealed=bool(r["concealed"]),
            link_key=r["link_key"],
        )

    # ------------------------------------------------------------------ Settings

    def load_ui_settings(self) -> UiSettings:
        with self._lock:
            if not self.ui_path.is_file():
                return UiSettings()
            try:
                raw = json.loads(self.ui_path.read_text(encoding="utf-8"))
            except Exception:
                return UiSettings()
            return UiSettings(
                language=str(raw.get("language", "ru")),
                theme_mode=_enum_or_default(ThemeMode, raw.get("theme_mode"), ThemeMode.SYSTEM),
                accent=_enum_or_default(Accent, raw.get("accent"), Accent.SKY),
                custom_accent=int(raw.get("custom_accent", 0xFF6FACED)),
                slow_animations=bool(raw.get("slow_animations", False)),
                simple_transitions=bool(raw.get("simple_transitions", False)),
                grayscale_offline=bool(raw.get("grayscale_offline", False)),
                mask_addresses=bool(raw.get("mask_addresses", False)),
                font_id=str(raw.get("font_id", "inter")),
                flag_style=_enum_or_default(FlagStyle, raw.get("flag_style"), FlagStyle.TWEMOJI),
                emoji_stickers=bool(raw.get("emoji_stickers", True)),
                wallpaper_dim=float(raw.get("wallpaper_dim", 0.4)),
                wallpaper_dim_screens=float(raw.get("wallpaper_dim_screens", 0.5)),
                wallpaper_blur=float(raw.get("wallpaper_blur", 0.25)),
                wallpaper_dim_tone=_enum_or_default(
                    DimTone, raw.get("wallpaper_dim_tone"), DimTone.AUTO
                ),
                wallpaper_text_dark=bool(raw.get("wallpaper_text_dark", False)),
                wallpaper_page_zoom=bool(raw.get("wallpaper_page_zoom", True)),
                surface_opacity=float(raw.get("surface_opacity", 1.0)),
                navigation_bar_blur=bool(raw.get("navigation_bar_blur", True)),
                navigation_bar_blur_intensity=float(raw.get("navigation_bar_blur_intensity", 0.60)),
                classic_navigation_bar=raw.get("classic_navigation_bar"),
                compact_layout=raw.get("compact_layout"),
                wallpaper_offset_x=float(raw.get("wallpaper_offset_x", 0.0)),
                wallpaper_offset_y=float(raw.get("wallpaper_offset_y", 0.0)),
                wallpaper_user_scale=float(raw.get("wallpaper_user_scale", 1.0)),
                spoof_mode=_enum_or_default(SpoofMode, raw.get("spoof_mode"), SpoofMode.HAPP),
                happ_app_version=str(raw.get("happ_app_version", "")),
                incy_app_version=str(raw.get("incy_app_version", "4.0.1")),
                happ_os=str(raw.get("happ_os", "Linux")),
                happ_os_version=str(raw.get("happ_os_version", "")),
                happ_device_model=str(raw.get("happ_device_model", "")),
                happ_locale=str(raw.get("happ_locale", "")),
                happ_user_id=str(raw.get("happ_user_id", "")),
                happ_hwid=str(raw.get("happ_hwid", "")),
                happ_send_hwid=bool(raw.get("happ_send_hwid", True)),
                show_tray_icon=bool(raw.get("show_tray_icon", True)),
                start_minimized=bool(raw.get("start_minimized", False)),
            )

    def save_ui_settings(self, settings: UiSettings) -> None:
        with self._lock:
            payload = asdict(settings)
            for k, v in list(payload.items()):
                if hasattr(v, "value"):
                    payload[k] = v.value
            atomic_write_text(self.ui_path, json.dumps(payload, indent=2, ensure_ascii=False))

    def load_connection_settings(self) -> ConnectionSettings:
        with self._lock:
            if not self.conn_path.is_file():
                return ConnectionSettings()
            try:
                raw = json.loads(self.conn_path.read_text(encoding="utf-8"))
            except Exception:
                return ConnectionSettings()
            cr_raw = raw.get("custom_routing") or {}
            cr = CustomRouting(
                enabled=bool(cr_raw.get("enabled", False)),
                blocked=tuple(cr_raw.get("blocked") or ()),
                direct=tuple(cr_raw.get("direct") or ()),
                proxy=tuple(cr_raw.get("proxy") or ()),
                custom_geosite=bool(cr_raw.get("custom_geosite", False)),
                custom_geoip=bool(cr_raw.get("custom_geoip", False)),
                geodata_revision=int(cr_raw.get("geodata_revision", 0)),
                geosite_url=str(cr_raw.get("geosite_url", "")),
                geoip_url=str(cr_raw.get("geoip_url", "")),
                stage_order=tuple(
                    _enum_or_default(CustomRouteStage, s, CustomRouteStage.BLOCKED)
                    for s in (cr_raw.get("stage_order") or ("BLOCKED", "DIRECT", "PROXY"))
                ),
            )
            socks_port = int(raw.get("local_socks_port", 10808))
            http_port = int(raw.get("local_http_port", 10809))
            if not (1024 <= socks_port <= 65535):
                socks_port = 10808
            if not (1024 <= http_port <= 65535):
                http_port = 10809
            def _app_tuple(val: object) -> tuple[str, ...]:
                if not isinstance(val, (list, tuple)):
                    return ()
                return tuple(
                    dict.fromkeys(
                        str(x).strip()
                        for x in val
                        if x is not None and str(x).strip()
                    )
                )

            return ConnectionSettings(
                selected_subscription_id=raw.get("selected_subscription_id") or None,
                selected_profile_id=raw.get("selected_profile_id") or None,
                tunnel_mode=_enum_or_default(TunnelMode, raw.get("tunnel_mode"), TunnelMode.TUN),
                routing_mode=_enum_or_default(
                    RoutingMode, raw.get("routing_mode"), RoutingMode.DISABLED
                ),
                servers_sort=_enum_or_default(
                    ServersSort, raw.get("servers_sort"), ServersSort.DEFAULT
                ),
                delay_test_url=str(
                    raw.get("delay_test_url") or "https://www.gstatic.com/generate_204"
                ),
                auto_reconnect=bool(raw.get("auto_reconnect", False)),
                bypass_lan=bool(raw.get("bypass_lan", True)),
                zapret_compat=bool(raw.get("zapret_compat", False)),
                zapret_strategy=normalize_zapret_strategy(raw.get("zapret_strategy")),
                direct_apps=_app_tuple(raw.get("direct_apps")),
                zapret_apps=_app_tuple(raw.get("zapret_apps")),
                random_local_port=bool(raw.get("random_local_port", False)),
                local_socks_port=socks_port,
                local_http_port=http_port,
                set_system_proxy=bool(raw.get("set_system_proxy", True)),
                tun_mtu=int(raw.get("tun_mtu", 1500)),
                tun_name=str(raw.get("tun_name") or "chumpy0"),
                dns_servers=tuple(raw.get("dns_servers") or ("1.1.1.1", "8.8.8.8")),
                custom_routing=cr,
            )

    def save_connection_settings(self, settings: ConnectionSettings) -> None:
        with self._lock:
            payload = asdict(settings)
            payload["tunnel_mode"] = settings.tunnel_mode.value
            payload["routing_mode"] = settings.routing_mode.value
            payload["servers_sort"] = settings.servers_sort.value
            payload["dns_servers"] = list(settings.dns_servers)
            payload["direct_apps"] = list(settings.direct_apps)
            payload["zapret_apps"] = list(settings.zapret_apps)
            payload["custom_routing"]["blocked"] = list(settings.custom_routing.blocked)
            payload["custom_routing"]["direct"] = list(settings.custom_routing.direct)
            payload["custom_routing"]["proxy"] = list(settings.custom_routing.proxy)
            payload["custom_routing"]["stage_order"] = [
                s.value for s in settings.custom_routing.stage_order
            ]
            atomic_write_text(self.conn_path, json.dumps(payload, indent=2, ensure_ascii=False))

    # ------------------------------------------------------------------ Daily traffic (7 days)

    def load_daily_traffic(self) -> list[DailyTraffic]:
        with self._lock:
            today = int(time.time() // 86400)
            min_day = today - 6
            existing: dict[int, DailyTraffic] = {}
            if self.traffic_path.is_file():
                try:
                    raw = json.loads(self.traffic_path.read_text(encoding="utf-8"))
                    for item in raw.get("days", []):
                        day = int(item["epoch_day"])
                        if day >= min_day:
                            existing[day] = DailyTraffic(
                                epoch_day=day,
                                rx=max(0, int(item.get("rx", 0))),
                                tx=max(0, int(item.get("tx", 0))),
                            )
                except Exception:
                    pass
            return [
                existing.get(d, DailyTraffic(epoch_day=d, rx=0, tx=0))
                for d in range(min_day, today + 1)
            ]

    def record_daily_traffic(self, rx_delta: int, tx_delta: int) -> list[DailyTraffic]:
        with self._lock:
            days = {d.epoch_day: d for d in self.load_daily_traffic()}
            today = int(time.time() // 86400)
            cur = days.get(today, DailyTraffic(epoch_day=today, rx=0, tx=0))
            days[today] = DailyTraffic(
                epoch_day=today, rx=cur.rx + max(0, rx_delta), tx=cur.tx + max(0, tx_delta)
            )
            ordered = [days[k] for k in sorted(days)]
            atomic_write_text(
                self.traffic_path,
                json.dumps(
                    {"version": 1, "days": [asdict(d) for d in ordered]}, indent=2
                ),
            )
            return ordered
