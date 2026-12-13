"""Top-level subscription body decoder and profile parser."""

from __future__ import annotations

import re

from .clash_parser import parse_clash_yaml
from .config_parser import parse_raw_configs
from .link_parsers import parse_http_proxy, parse_link, parse_wireguard_conf
from .link_utils import decode_base64_or_empty
from .models import Profile
from .subscription_headers import body_parameter

_CLASH_PROXIES_RE = re.compile(r"(?m)^proxies:")


def decode_body(body: str) -> str:
    trimmed = body.strip().lstrip("\ufeff").strip()
    if (
        trimmed.startswith(("#", "//", "/*", "{", "["))
        or _CLASH_PROXIES_RE.search(trimmed)
        or "://" in trimmed
    ):
        return trimmed
    decoded = decode_base64_or_empty(trimmed).strip().lstrip("\ufeff").strip()
    return decoded if decoded else trimmed


def _content_body(body: str) -> str:
    decoded = decode_body(body)
    lines = [line for line in decoded.splitlines() if body_parameter(line) is None]
    return "\n".join(lines).strip()


def is_nested_subscription_url(body: str) -> str | None:
    lines = [
        line.strip()
        for line in _content_body(body).splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if len(lines) != 1:
        return None
    line = lines[0]
    if line.lower().startswith(("http://", "https://")):
        return line
    return None


def parse_subscription_body(body: str) -> list[Profile]:
    """Decode and parse share links, WireGuard .conf, Xray/Sing-box JSON, or Clash YAML."""
    text = _content_body(body)
    first_non_comment = next(
        (line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")),
        "",
    )
    if first_non_comment.lower() == "[interface]":
        wg = parse_wireguard_conf(text)
        return [wg] if wg is not None else []

    raw_profiles = parse_raw_configs(text)
    if raw_profiles is not None:
        deduped: list[Profile] = []
        seen_raw: set[tuple] = set()
        for p in raw_profiles:
            sig = (p.compute_link_key(), p.remarks, p.routing_rules, p.geodata_sources, p.hidden)
            if sig not in seen_raw:
                seen_raw.add(sig)
                deduped.append(p)
        return deduped

    clash_profiles = parse_clash_yaml(text)
    if clash_profiles is not None:
        return clash_profiles

    profiles: list[Profile] = []
    seen_keys: set[str] = set()
    for line in text.splitlines():
        prof = parse_http_proxy(line) or parse_link(line)
        if prof is not None:
            key = prof.compute_link_key()
            if key not in seen_keys:
                seen_keys.add(key)
                profiles.append(prof)
    return profiles
