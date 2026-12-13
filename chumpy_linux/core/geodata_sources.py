"""Geodata source URL parsing and routing rule remapping."""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlsplit

from .link_utils import decode_base64, decode_uri_component

MAX_HAPP_HEADER_CHARS = 256 * 1024
_FILENAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\.dat")

_ROUTING_PREFIXES = (
    "happ://routing/onadd/",
    "happ://routing/add/",
    "incy://routing/onadd/",
    "incy://routing/add/",
    "://routing/onadd/",
    "://routing/add/",
)

_REMOTE_PREFIXES = _ROUTING_PREFIXES + (
    "incy://autorouting/onadd/",
    "incy://autorouting/add/",
    "://autorouting/onadd/",
    "://autorouting/add/",
)


def web_url(value: str) -> str | None:
    trimmed = value.strip()
    if not trimmed or len(trimmed) > 8192:
        return None
    parts = urlsplit(trimmed)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    if parts.username or parts.password:
        return None
    return trimmed


def valid_filename(name: str) -> bool:
    return bool(_FILENAME_RE.fullmatch(name)) and ".." not in name


def filename_for(url: str) -> str:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return f"provider-{digest}.dat"


def remote_profile_url(value: str) -> str | None:
    trimmed = value.strip()
    low = trimmed.lower()
    for prefix in _REMOTE_PREFIXES:
        if low.startswith(prefix):
            payload = decode_uri_component(trimmed[len(prefix) :])
            return web_url(payload)
    return None


def from_routing_body(body: str) -> str:
    try:
        text = body.strip().lstrip("\ufeff")
        low = text.lower()
        payload = text
        for prefix in _ROUTING_PREFIXES:
            if low.startswith(prefix):
                payload = decode_uri_component(text[len(prefix) :])
                break
        decoded = payload if payload.startswith("{") else (decode_base64(payload) or "")
        if not decoded:
            return ""
        cfg = json.loads(decoded)
        if not isinstance(cfg, dict):
            return ""
        ci = {k.lower(): v for k, v in cfg.items() if isinstance(k, str)}
        sources: dict[str, str] = {}
        for key, filename in (("geoipurl", "geoip.dat"), ("geositeurl", "geosite.dat")):
            val = ci.get(key)
            if isinstance(val, str):
                cleaned = web_url(val)
                if cleaned:
                    sources[filename] = cleaned
        return json.dumps(sources) if sources else ""
    except Exception:
        return ""


def from_happ_header(header: str) -> str:
    value = header.strip()
    if len(value) > MAX_HAPP_HEADER_CHARS:
        return ""
    return from_routing_body(value)


def from_config(config: dict) -> str:
    sources: dict[str, str] = {}
    geodata = config.get("geodata")
    if isinstance(geodata, dict):
        assets = geodata.get("assets")
        if isinstance(assets, list):
            for entry in assets:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("file") or "")
                url = str(entry.get("url") or "")
                if valid_filename(name) and url.strip():
                    sources[name] = url
    geox = config.get("geox-url")
    if isinstance(geox, dict):
        for key in ("geoip", "geosite"):
            val = geox.get(key)
            if isinstance(val, str) and val.strip():
                sources.setdefault(f"{key}.dat", val)
    return json.dumps(sources) if sources else ""


def parse_sources(sources: str) -> dict[str, str]:
    if not sources.strip():
        return {}
    obj = json.loads(sources)
    if not isinstance(obj, dict):
        raise ValueError("Invalid geodata sources")
    out: dict[str, str] = {}
    for k, v in obj.items():
        if not isinstance(k, str) or not valid_filename(k) or not isinstance(v, str):
            raise ValueError("Invalid geodata source entry")
        out[k] = v
    return out


def parse_sources_safely(sources: str) -> dict[str, str]:
    try:
        return parse_sources(sources)
    except Exception:
        return {}


def merge_sources(defaults: str | dict[str, str], overrides: str) -> str:
    base = parse_sources_safely(defaults) if isinstance(defaults, str) else dict(defaults)
    base.update(parse_sources_safely(overrides))
    return json.dumps(base) if base else ""


def rewrite_rule(rule: dict, sources: str) -> dict:
    files = parse_sources_safely(sources)
    if not files:
        return rule

    def remap(val):
        if not isinstance(val, str):
            return val
        if val.startswith("geosite:"):
            name, cat = "geosite.dat", val[len("geosite:") :]
        elif val.startswith("geoip:"):
            name, cat = "geoip.dat", val[len("geoip:") :]
        elif val.startswith("ext:"):
            rest = val[len("ext:") :]
            name = rest.split(":", 1)[0]
            cat = rest.split(":", 1)[1] if ":" in rest else ""
        else:
            return val
        url = files.get(name)
        return f"ext:{filename_for(url)}:{cat}" if url else val

    out = dict(rule)
    for key in ("domain", "ip", "source"):
        if key in out:
            item = out[key]
            out[key] = [remap(v) for v in item] if isinstance(item, list) else remap(item)
    return out
