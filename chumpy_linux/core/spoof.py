"""Happ / INCY client identity spoofing for subscription fetches."""

from __future__ import annotations

import locale as py_locale
import os
import platform
import secrets
from dataclasses import dataclass, replace

from chumpy_linux import __version__
from .models import SpoofMode, SubscriptionRequestSettings, UiSettings

DEFAULT_APP_VERSION = "4.11.2"
DEFAULT_INCY_APP_VERSION = "4.0.1"
DEFAULT_OS = "Linux"
DEFAULT_LOCALE = "en"


@dataclass(frozen=True)
class Fingerprint:
    app_version: str
    os: str
    os_version: str
    device_model: str
    locale: str
    user_id: str
    hwid: str
    incy: bool = False
    send_hwid: bool = True
    user_agent_override: str | None = None


def random_user_id() -> str:
    """Generate a 20-digit numeric user id (first digit 1-9)."""
    first = str(secrets.randbelow(9) + 1)
    rest = "".join(str(secrets.randbelow(10)) for _ in range(19))
    return first + rest


def random_hwid() -> str:
    """Generate a 16-hex-character HWID."""
    return secrets.token_hex(8)


def default_os_version() -> str:
    rel = platform.release().strip()
    return rel or "6.12"


def default_device_model() -> str:
    try:
        with open("/sys/class/dmi/id/product_name", "r", encoding="utf-8") as f:
            name = f.read().strip()
            if name:
                return name[:64]
    except OSError:
        pass
    return platform.machine() or "Linux PC"


def default_locale() -> str:
    lang = os.environ.get("LANG", "") or (py_locale.getlocale()[0] or "")
    code = lang.split(".", 1)[0].split("_", 1)[0][:2].strip()
    return code or DEFAULT_LOCALE


def happ_fingerprint(settings: UiSettings) -> Fingerprint | None:
    if settings.spoof_mode == SpoofMode.OFF:
        return None
    incy = settings.spoof_mode == SpoofMode.INCY
    app_ver = (
        (settings.incy_app_version.strip() or DEFAULT_INCY_APP_VERSION)
        if incy
        else (settings.happ_app_version.strip() or DEFAULT_APP_VERSION)
    )
    return Fingerprint(
        app_version=app_ver,
        os=settings.happ_os.strip() or DEFAULT_OS,
        os_version=settings.happ_os_version.strip() or default_os_version(),
        device_model=settings.happ_device_model.strip() or default_device_model(),
        locale=settings.happ_locale.strip() or default_locale(),
        user_id=settings.happ_user_id.strip() or random_user_id(),
        hwid=settings.happ_hwid.strip() or random_hwid(),
        incy=incy,
        send_hwid=settings.happ_send_hwid,
    )


def override_fingerprint(
    global_fp: Fingerprint | None,
    req: SubscriptionRequestSettings,
    fallback: Fingerprint | None = None,
) -> Fingerprint | None:
    mode = req.spoof_mode or (
        SpoofMode.OFF
        if global_fp is None
        else SpoofMode.INCY
        if global_fp.incy
        else SpoofMode.HAPP
    )
    if mode == SpoofMode.OFF:
        return None
    base = global_fp or fallback
    if base is None:
        return None
    incy = mode == SpoofMode.INCY
    app_ver = (req.app_version or "").strip() or (
        (DEFAULT_INCY_APP_VERSION if incy else DEFAULT_APP_VERSION)
        if incy != base.incy
        else base.app_version
    )
    return replace(
        base,
        app_version=app_ver,
        incy=incy,
        user_id=(req.user_id or "").strip() or base.user_id,
        hwid=(req.hwid or "").strip() or base.hwid,
        os=(req.os or "").strip() or base.os,
        os_version=(req.os_version or "").strip() or base.os_version,
        device_model=(req.device_model or "").strip() or base.device_model,
        locale=(req.locale or "").strip() or base.locale,
        send_hwid=req.send_hwid if req.send_hwid is not None else base.send_hwid,
        user_agent_override=(req.user_agent or "").strip() or None,
    )


def build_spoof_headers(
    fp: Fingerprint | None, app_version: str = __version__
) -> dict[str, str]:
    if fp is None:
        return {"User-Agent": "Chumpy/1.0 (Linux) v2rayNG/1.10"}
    prefix = "INCY" if fp.incy else "Happ"
    ua = (
        fp.user_agent_override
        if fp.user_agent_override
        else f"{prefix}/{fp.app_version}/{fp.os}/Chumpy/{app_version}/{fp.user_id}"
    )
    headers = {
        "User-Agent": ua,
        "x-device-locale": fp.locale,
        "x-device-os": fp.os,
        "x-ver-os": fp.os_version,
        "x-device-model": fp.device_model,
        "accept-encoding": "gzip",
    }
    if fp.send_hwid:
        headers["x-hwid"] = fp.hwid
        if fp.incy:
            headers["X-Device-ID"] = fp.hwid
    return headers
