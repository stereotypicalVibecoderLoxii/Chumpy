"""String and URI utilities shared across share-link and subscription parsers."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit


def decode_base64_bytes(text: str) -> bytes | None:
    """Decode standard or URL-safe base64, tolerating whitespace and stripped padding."""
    cleaned = "".join(text.split())
    if not cleaned:
        return None
    padded = cleaned + "=" * ((4 - len(cleaned) % 4) % 4)
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            return decoder(padded, validate=True)
        except Exception:
            pass
    # Fallback without strict validation for slightly non-canonical inputs.
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            return decoder(padded)
        except Exception:
            pass
    return None


def decode_base64(text: str) -> str | None:
    """Decode base64 into UTF-8 text; returns None if invalid."""
    raw = decode_base64_bytes(text)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def decode_base64_or_empty(text: str) -> str:
    return decode_base64(text) or ""


def decode_uri_component(text: str) -> str:
    """Decode percent-encoded URI component while keeping literal '+' intact."""
    try:
        return unquote(text)
    except Exception:
        return text


def encode_uri_component(text: str) -> str:
    try:
        return quote(text, safe="")
    except Exception:
        return text


def fix_illegal_url(url: str) -> str:
    return url.replace(" ", "%20").replace("|", "%7C")


def is_ipv6_address(address: str) -> bool:
    return address.count(":") >= 2 and not address.startswith("[")


def ipv6_brackets(address: str | None) -> str:
    if not address:
        return ""
    if is_ipv6_address(address) and "[" not in address:
        return f"[{address}]"
    return address


def parse_port(raw: str | int | float | None) -> int:
    if raw is None:
        return 0
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw)
    cleaned = str(raw).split("#", 1)[0].strip()
    if not cleaned:
        return 0
    try:
        return int(cleaned)
    except ValueError:
        try:
            return int(float(cleaned))
        except ValueError:
            return 0


@dataclass(frozen=True)
class ParsedUri:
    scheme: str
    raw_user_info: str
    user_info: str
    host: str
    port: int
    raw_path: str
    raw_query: str | None
    raw_fragment: str


def parse_uri(url: str) -> ParsedUri | None:
    """Parse URI into components without dropping empty queries or raw userinfo."""
    try:
        fixed = fix_illegal_url(url.strip())
        parts = urlsplit(fixed)
    except Exception:
        return None
    if not parts.scheme:
        return None

    netloc = parts.netloc
    raw_user_info = ""
    hostport = netloc
    if "@" in netloc:
        raw_user_info, hostport = netloc.rsplit("@", 1)

    host = ""
    port = -1
    if hostport.startswith("["):
        end_bracket = hostport.find("]")
        if end_bracket < 0:
            return None
        host = hostport[1:end_bracket]
        rest = hostport[end_bracket + 1 :]
        if rest.startswith(":"):
            port_str = rest[1:]
            if not port_str.isdigit():
                return None
            port = int(port_str)
        elif rest:
            return None
    else:
        if ":" in hostport:
            h, p = hostport.rsplit(":", 1)
            if not p.isdigit():
                return None
            host = h
            port = int(p)
        else:
            host = hostport

    if host:
        try:
            host = host.encode("ascii").decode("idna")
        except Exception:
            pass

    raw_query: str | None = parts.query if "?" in fixed.split("#", 1)[0] else None
    return ParsedUri(
        scheme=parts.scheme.lower(),
        raw_user_info=raw_user_info,
        user_info=decode_uri_component(raw_user_info),
        host=host,
        port=port,
        raw_path=parts.path,
        raw_query=raw_query,
        raw_fragment=parts.fragment,
    )


def query_params(uri: ParsedUri) -> dict[str, str]:
    if not uri.raw_query:
        return {}
    result: dict[str, str] = {}
    for pair in uri.raw_query.split("&"):
        if not pair:
            continue
        if "=" not in pair:
            result[pair] = ""
        else:
            k, v = pair.split("=", 1)
            result[k] = decode_uri_component(v)
    return result
