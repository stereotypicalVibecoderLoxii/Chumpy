"""Subscription HTTP header and #-comment metadata parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .geodata_sources import from_happ_header, remote_profile_url, web_url
from .link_utils import decode_base64, decode_uri_component

_BODY_KEYS = frozenset(
    {
        "subscription-userinfo",
        "profile-title",
        "profile-update-interval",
        "routing",
        "autorouting",
        "profile-logo",
        "support-url",
        "profile-web-page-url",
        "announce",
    }
)

_FILENAME_RE = re.compile(r'filename\*?="?([^";]+)"?')


@dataclass(frozen=True)
class SubscriptionMetadata:
    title: str | None = None
    upload_bytes: int = 0
    download_bytes: int = 0
    total_bytes: int = 0
    expire_epoch_seconds: int = 0
    update_interval_hours: int | None = None
    geodata_sources: str = ""
    routing_profile_url: str | None = None
    logo_url: str | None = None
    support_url: str | None = None
    web_page_url: str | None = None
    announcement: str | None = None


def body_parameter(line: str) -> tuple[str, str] | None:
    comment = line.lstrip()
    if not comment.startswith("#") or ":" not in comment:
        return None
    key, value = comment[1:].split(":", 1)
    norm_key = key.strip().lower()
    if norm_key not in _BODY_KEYS:
        return None
    return norm_key, value.strip()


def parse_response_metadata(
    headers: dict[str, list[str]], text: str
) -> SubscriptionMetadata:
    params: dict[str, list[str]] = {}
    for line in text.splitlines():
        parsed = body_parameter(line)
        if parsed and parsed[1]:
            params.setdefault(parsed[0], [parsed[1]])
    for key, values in headers.items():
        if values and values[0].strip():
            params[key.lower()] = values
    return parse_headers(params)


def parse_headers(headers: dict[str, list[str]]) -> SubscriptionMetadata:
    ci = {k.lower(): v for k, v in headers.items()}

    def first(name: str) -> str | None:
        vals = ci.get(name.lower())
        if not vals:
            return None
        v = vals[0].strip()
        return v or None

    meta = SubscriptionMetadata()
    userinfo = first("subscription-userinfo")
    if userinfo:
        c = parse_userinfo(userinfo)
        meta = replace(
            meta,
            upload_bytes=c.upload_bytes,
            download_bytes=c.download_bytes,
            total_bytes=c.total_bytes,
            expire_epoch_seconds=c.expire_epoch_seconds,
        )

    title_hdr = first("profile-title")
    if title_hdr:
        t = parse_title(title_hdr)
        if t:
            meta = replace(meta, title=t)

    disp = first("content-disposition")
    if disp and meta.title is None:
        fn = parse_filename(disp)
        if fn:
            meta = replace(meta, title=fn)

    interval = first("profile-update-interval")
    if interval:
        hours = parse_update_interval(interval)
        if hours is not None:
            meta = replace(meta, update_interval_hours=hours)

    routing = first("routing")
    autorouting = first("autorouting")
    remote = (
        remote_profile_url(autorouting)
        if autorouting
        else remote_profile_url(routing)
        if routing
        else None
    )
    meta = replace(
        meta,
        geodata_sources=from_happ_header(routing) if routing else "",
        routing_profile_url=remote,
        logo_url=first("profile-logo"),
        support_url=web_url(first("support-url") or ""),
        web_page_url=web_url(first("profile-web-page-url") or ""),
        announcement=_parse_announcement(first("announce")),
    )
    return meta


def _parse_announcement(value: str | None) -> str | None:
    if not value:
        return None
    trimmed = value.strip()
    if trimmed.lower().startswith("base64:"):
        decoded = decode_base64(trimmed.split(":", 1)[1])
        if decoded is None:
            return None
        text = decoded
    else:
        text = trimmed
    cleaned = text.strip()[:4096]
    return cleaned or None


def parse_userinfo(value: str) -> SubscriptionMetadata:
    upload = download = total = expire = 0
    for part in value.split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        try:
            num = int(v.strip())
        except ValueError:
            continue
        lk = k.strip().lower()
        if lk == "upload":
            upload = num
        elif lk == "download":
            download = num
        elif lk == "total":
            total = num
        elif lk == "expire":
            expire = num
    return SubscriptionMetadata(
        upload_bytes=upload,
        download_bytes=download,
        total_bytes=total,
        expire_epoch_seconds=expire,
    )


def parse_title(value: str) -> str | None:
    trimmed = value.strip()
    if not trimmed:
        return None
    if trimmed.lower().startswith("base64:"):
        decoded = decode_base64(trimmed.split(":", 1)[1])
        return decoded.strip() if decoded and decoded.strip() else None
    decoded_url = decode_uri_component(trimmed).strip()
    return decoded_url or None


def parse_filename(value: str) -> str | None:
    m = _FILENAME_RE.search(value)
    if not m:
        return None
    name = m.group(1).strip()
    for suffix in (".txt", ".list"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name or None


def parse_update_interval(value: str) -> int | None:
    raw = value.strip().split(";", 1)[0]
    try:
        hours = float(raw)
    except ValueError:
        return None
    return max(1, int(hours)) if hours > 0 else None
