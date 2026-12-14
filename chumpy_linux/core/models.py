"""Domain types and settings models for Chumpy Linux."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from enum import Enum


STANDALONE_SUBSCRIPTION_ID = "standalone"


class TunnelMode(str, Enum):
    """Operating mode of the tunnel engine (Happ-style selector)."""

    TUN = "TUN"
    PROXY = "PROXY"
    MIXED = "MIXED"


class TunnelState(str, Enum):
    """Lifecycle states of the active tunnel session."""

    DOWN = "DOWN"
    CONNECTING = "CONNECTING"
    UP = "UP"
    DISCONNECTING = "DISCONNECTING"


class ProfileType(str, Enum):
    """Supported outbound proxy profile types."""

    VMESS = "VMESS"
    VLESS = "VLESS"
    TROJAN = "TROJAN"
    SHADOWSOCKS = "SHADOWSOCKS"
    SOCKS = "SOCKS"
    WIREGUARD = "WIREGUARD"
    HYSTERIA2 = "HYSTERIA2"
    BALANCER = "BALANCER"
    HTTP = "HTTP"
    NAIVE = "NAIVE"


class RoutingMode(str, Enum):
    """Preset routing modes matching upstream Chumpy."""

    DISABLED = ("DISABLED", None)
    GLOBAL = ("GLOBAL", None)
    BYPASS_RU = ("BYPASS_RU", "ru")
    BYPASS_CN = ("BYPASS_CN", "cn")
    BYPASS_IR = ("BYPASS_IR", "ir")
    BYPASS_AF = ("BYPASS_AF", "af")
    BYPASS_ID = ("BYPASS_ID", "id")
    BYPASS_TR = ("BYPASS_TR", "tr")
    BYPASS_BR = ("BYPASS_BR", "br")

    def __new__(cls, value: str, region: str | None) -> RoutingMode:
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.region = region
        return obj


class CustomRouteStage(str, Enum):
    """Stages of custom routing rules."""

    BLOCKED = "BLOCKED"
    DIRECT = "DIRECT"
    PROXY = "PROXY"


class ThemeMode(str, Enum):
    SYSTEM = "SYSTEM"
    LIGHT = "LIGHT"
    DARK = "DARK"
    AMOLED = "AMOLED"


class Accent(str, Enum):
    ADAPTIVE = ("ADAPTIVE", 0.0)
    WALLPAPER_1 = ("WALLPAPER_1", 0.0)
    WALLPAPER_2 = ("WALLPAPER_2", 0.0)
    WALLPAPER_3 = ("WALLPAPER_3", 0.0)
    RED = ("RED", 4.0)
    ORANGE = ("ORANGE", 30.0)
    YELLOW = ("YELLOW", 52.0)
    GREEN = ("GREEN", 145.0)
    SKY = ("SKY", 211.0)
    BLUE = ("BLUE", 217.0)
    INDIGO = ("INDIGO", 248.0)
    VIOLET = ("VIOLET", 285.0)
    MONO = ("MONO", 0.0)
    RAINBOW = ("RAINBOW", 0.0)
    CUSTOM = ("CUSTOM", 0.0)

    def __new__(cls, value: str, hue: float) -> Accent:
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.hue = hue
        return obj

    @property
    def from_wallpaper(self) -> bool:
        return self in (Accent.WALLPAPER_1, Accent.WALLPAPER_2, Accent.WALLPAPER_3)

    @property
    def seed_index(self) -> int:
        return (
            0
            if self == Accent.WALLPAPER_1
            else 1
            if self == Accent.WALLPAPER_2
            else 2
            if self == Accent.WALLPAPER_3
            else -1
        )


class SpoofMode(str, Enum):
    HAPP = "HAPP"
    INCY = "INCY"
    OFF = "OFF"


class FlagStyle(str, Enum):
    TWEMOJI = "TWEMOJI"
    SYSTEM = "SYSTEM"
    GLOBE = "GLOBE"


class DimTone(str, Enum):
    AUTO = "AUTO"
    LIGHT = "LIGHT"
    DARK = "DARK"


class ServersSort(str, Enum):
    DEFAULT = "DEFAULT"
    NAME = "NAME"
    PING = "PING"
    LAST_USED = "LAST_USED"


@dataclass(frozen=True)
class SubscriptionRequestSettings:
    """Per-subscription request fingerprint overrides; None inherits global settings."""

    spoof_mode: SpoofMode | None = None
    send_hwid: bool | None = None
    app_version: str | None = None
    user_agent: str | None = None
    user_id: str | None = None
    hwid: str | None = None
    os: str | None = None
    os_version: str | None = None
    device_model: str | None = None
    locale: str | None = None


@dataclass(frozen=True)
class Subscription:
    """One subscription group or metadata record."""

    id: str
    name: str = ""
    url: str = ""
    created_at: int = 0
    last_update_attempt: int = 0
    last_update_success: int = 0
    update_interval_hours: int | None = None
    auto_update: bool = True
    upload_bytes: int = 0
    download_bytes: int = 0
    total_bytes: int = 0
    expire_epoch_seconds: int = 0
    last_error: str | None = None
    logo_path: str | None = None
    pinned: bool = False
    support_url: str | None = None
    web_page_url: str | None = None
    announcement: str | None = None
    request_settings: SubscriptionRequestSettings = field(
        default_factory=SubscriptionRequestSettings
    )


@dataclass(frozen=True)
class Profile:
    """One server or balancer profile imported from a link, raw config, or Clash YAML."""

    id: str = ""
    subscription_id: str | None = None
    type: ProfileType = ProfileType.VLESS
    remarks: str = ""
    order: int = 0
    source_link: str | None = None

    server: str = ""
    server_port: int = 0
    password: str = ""
    method: str = ""
    username: str = ""

    network: str = "tcp"
    header_type: str = ""
    host: str = ""
    path: str = ""
    seed: str = ""
    service_name: str = ""
    authority: str = ""
    mode: str = ""
    xhttp_extra: str | None = None

    security: str = ""
    sni: str = ""
    alpn: str = ""
    fingerprint: str = ""
    flow: str = ""
    allow_insecure: bool = False
    tls_trust_certificate: str | None = None
    public_key: str = ""
    short_id: str = ""
    spider_x: str = ""

    obfs_password: str = ""
    port_hopping: str = ""
    port_hopping_interval: str = ""
    hysteria_up_mbps: int | None = None
    hysteria_down_mbps: int | None = None

    wg_secret_key: str = ""
    wg_preshared_key: str = ""
    wg_local_address: str = ""
    wg_mtu: int = 0
    wg_reserved: str = ""

    balancer_strategy: str = ""
    balancer_members: str = ""

    routing_rules: str = ""
    geodata_sources: str = ""
    hidden: bool = False

    test_delay_millis: int | None = None
    last_test_at: int | None = None
    last_used_at: int | None = None
    pinned: bool = False
    concealed: bool = False
    link_key: str = ""

    @property
    def balancer_member_keys(self) -> list[str]:
        return [line for line in self.balancer_members.split("\n") if line.strip()]

    def display_label(self, mask_addresses: bool = False) -> str:
        generated_naive = (
            self.type == ProfileType.NAIVE and self.remarks == f"NaiveProxy · {self.server}"
        )
        if self.remarks and not generated_naive:
            return self.remarks
        return "" if mask_addresses else self.server

    def compute_link_key(self) -> str:
        if self.type == ProfileType.BALANCER:
            parts = [self.type.value, self.remarks, self.balancer_strategy]
        else:
            parts = [
                self.type.value,
                self.server,
                str(self.server_port),
                self.password,
                self.method,
                self.username,
                self.network,
                self.header_type,
                self.host,
                self.path,
                self.seed,
                self.service_name,
                self.authority,
                self.mode,
                self.xhttp_extra or "",
                self.security,
                self.sni,
                self.alpn,
                self.fingerprint,
                self.flow,
                "true" if self.allow_insecure else "false",
                self.public_key,
                self.short_id,
                self.spider_x,
                self.obfs_password,
                self.port_hopping,
                self.port_hopping_interval,
                self.wg_secret_key,
                self.wg_preshared_key,
                self.wg_local_address,
                str(self.wg_mtu),
                self.wg_reserved,
            ]
            if self.tls_trust_certificate is not None:
                parts.append(f"tlsTrustCertificate:{self.tls_trust_certificate}")
            if self.hysteria_up_mbps is not None:
                parts.append(f"hysteriaUpMbps:{self.hysteria_up_mbps}")
            if self.hysteria_down_mbps is not None:
                parts.append(f"hysteriaDownMbps:{self.hysteria_down_mbps}")
        canonical = "\x01".join(parts)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def with_link_key(self) -> Profile:
        return replace(self, link_key=self.compute_link_key())


@dataclass(frozen=True)
class CustomRouting:
    """Standalone routing stages replacing preset & panel routing when enabled."""

    enabled: bool = False
    blocked: tuple[str, ...] = ()
    direct: tuple[str, ...] = ()
    proxy: tuple[str, ...] = ()
    custom_geosite: bool = False
    custom_geoip: bool = False
    geodata_revision: int = 0
    geosite_url: str = ""
    geoip_url: str = ""
    stage_order: tuple[CustomRouteStage, ...] = (
        CustomRouteStage.BLOCKED,
        CustomRouteStage.DIRECT,
        CustomRouteStage.PROXY,
    )

    @property
    def entry_count(self) -> int:
        return len(self.blocked) + len(self.direct) + len(self.proxy)

    @property
    def geodata_overrides(self) -> dict[str, str]:
        if not self.enabled:
            return {}
        out: dict[str, str] = {}
        if self.custom_geosite:
            out["geosite.dat"] = "user-geosite.dat"
        if self.custom_geoip:
            out["geoip.dat"] = "user-geoip.dat"
        return out

    @property
    def geodata_sources(self) -> dict[str, str]:
        if not self.enabled:
            return {}
        out: dict[str, str] = {}
        if self.geosite_url.strip():
            out["geosite.dat"] = self.geosite_url.strip()
        if self.geoip_url.strip():
            out["geoip.dat"] = self.geoip_url.strip()
        return out


@dataclass(frozen=True)
class UiSettings:
    """User-facing visual, interaction, spoof, and wallpaper preferences."""

    language: str = "ru"
    theme_mode: ThemeMode = ThemeMode.SYSTEM
    accent: Accent = Accent.SKY
    custom_accent: int = 0xFF6FACED
    slow_animations: bool = False
    simple_transitions: bool = False
    grayscale_offline: bool = False
    mask_addresses: bool = False
    font_id: str = "inter"
    flag_style: FlagStyle = FlagStyle.TWEMOJI
    emoji_stickers: bool = True

    wallpaper_dim: float = 0.4
    wallpaper_dim_screens: float = 0.5
    wallpaper_blur: float = 0.25
    wallpaper_dim_tone: DimTone = DimTone.AUTO
    wallpaper_text_dark: bool = False
    wallpaper_page_zoom: bool = True
    surface_opacity: float = 1.0
    navigation_bar_blur: bool = True
    navigation_bar_blur_intensity: float = 0.60
    classic_navigation_bar: bool | None = None
    compact_layout: bool | None = None
    wallpaper_offset_x: float = 0.0
    wallpaper_offset_y: float = 0.0
    wallpaper_user_scale: float = 1.0

    spoof_mode: SpoofMode = SpoofMode.HAPP
    happ_app_version: str = ""
    incy_app_version: str = "4.0.1"
    happ_os: str = "Linux"
    happ_os_version: str = ""
    happ_device_model: str = ""
    happ_locale: str = ""
    happ_user_id: str = ""
    happ_hwid: str = ""
    happ_send_hwid: bool = True

    show_tray_icon: bool = True
    start_minimized: bool = False


@dataclass(frozen=True)
class ConnectionSettings:
    """Connection, routing, proxy, and TUN preferences."""

    selected_subscription_id: str | None = None
    selected_profile_id: str | None = None
    tunnel_mode: TunnelMode = TunnelMode.TUN
    routing_mode: RoutingMode = RoutingMode.DISABLED
    servers_sort: ServersSort = ServersSort.DEFAULT
    delay_test_url: str = "https://www.gstatic.com/generate_204"
    auto_reconnect: bool = False
    bypass_lan: bool = True
    zapret_compat: bool = False
    zapret_strategy: str = "general_alt9"
    direct_apps: tuple[str, ...] = ()
    zapret_apps: tuple[str, ...] = ()
    random_local_port: bool = False
    local_socks_port: int = 10808
    local_http_port: int = 10809
    set_system_proxy: bool = True
    tun_mtu: int = 1500
    tun_name: str = "chumpy0"
    dns_servers: tuple[str, ...] = ("1.1.1.1", "8.8.8.8")
    custom_routing: CustomRouting = field(default_factory=CustomRouting)


@dataclass(frozen=True)
class DailyTraffic:
    epoch_day: int
    rx: int
    tx: int


@dataclass(frozen=True)
class TrafficSample:
    timestamp_ms: int
    rx_bps: float
    tx_bps: float


@dataclass(frozen=True)
class LossBucket:
    timestamp_ms: int
    sent: int
    lost: int

    @property
    def loss_percent(self) -> float:
        return (self.lost / self.sent * 100.0) if self.sent > 0 else 0.0
