"""Parsers for proxy share links and WireGuard .conf files."""

from __future__ import annotations

import json
import re
from dataclasses import replace

from .link_utils import (
    ParsedUri,
    decode_base64_or_empty,
    decode_uri_component,
    ipv6_brackets,
    parse_port,
    parse_uri,
    query_params,
)
from .models import Profile, ProfileType

TLS = "tls"
REALITY = "reality"
DEFAULT_VMESS_SECURITY = "auto"
DEFAULT_WG_ADDRESS = "172.16.0.2/32"
DEFAULT_WG_MTU = 1420

_LEGACY_SS_RE = re.compile(r"^(.+?):(.*)@(.+?):(\d+)/?$")


def parse_link(link: str) -> Profile | None:
    """Parse a single share link into a Profile; returns None if unsupported or invalid."""
    raw = link.strip().lstrip("\ufeff").strip()
    scheme_end = raw.find("://")
    if scheme_end <= 0:
        return None
    normalized = raw[:scheme_end].lower() + raw[scheme_end:]

    parsed: Profile | None = None
    if normalized.startswith("vmess://"):
        parsed = _parse_vmess(normalized)
    elif normalized.startswith("vless://"):
        parsed = _parse_vless(normalized)
    elif normalized.startswith("trojan://"):
        parsed = _parse_trojan(normalized)
    elif normalized.startswith("ss://"):
        parsed = _parse_shadowsocks(normalized)
    elif normalized.startswith(("socks://", "socks5://")):
        parsed = _parse_socks(normalized)
    elif normalized.startswith(("hy2://", "hysteria2://")):
        parsed = _parse_hysteria2(normalized)
    elif normalized.startswith(("wireguard://", "wg://")):
        parsed = _parse_wireguard_uri(normalized)

    if parsed is None or not _is_valid_profile(parsed):
        return None
    return replace(parsed, source_link=raw).with_link_key()


def parse_http_proxy(line: str) -> Profile | None:
    """Parse bare http(s)://[user:pass@]host:port[#remarks] proxy lines."""
    raw = line.strip()
    is_https = raw.lower().startswith("https://")
    if not is_https and not raw.lower().startswith("http://"):
        return None
    uri = parse_uri(raw)
    if uri is None:
        return None
    if (
        not uri.host
        or not (1 <= uri.port <= 65535)
        or uri.raw_path not in ("", "/")
        or uri.raw_query is not None
    ):
        return None
    credentials = uri.raw_user_info
    username = decode_uri_component(credentials.split(":", 1)[0])
    password = decode_uri_component(credentials.split(":", 1)[1]) if ":" in credentials else ""
    if not username and password:
        return None
    return Profile(
        type=ProfileType.HTTP,
        remarks=decode_uri_component(uri.raw_fragment),
        server=uri.host,
        server_port=uri.port,
        username=username,
        password=password,
        security=TLS if is_https else "",
        source_link=raw,
    ).with_link_key()


def parse_wireguard_conf(text: str) -> Profile | None:
    """Parse a WireGuard .conf body (single [Interface] and single [Peer])."""
    iface: dict[str, str] = {}
    peer: dict[str, str] = {}
    section: str | None = None
    peers = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if low.startswith("[interface]"):
            section = "interface"
        elif low.startswith("[peer]"):
            peers += 1
            if peers > 1:
                return None
            section = "peer"
        elif line.startswith("["):
            section = None
        elif section is not None and "=" in line:
            k, v = line.split("=", 1)
            target = iface if section == "interface" else peer
            target[k.strip().lower()] = v.strip()

    endpoint = peer.get("endpoint", "")
    priv = iface.get("privatekey", "")
    pub = peer.get("publickey", "")
    if not endpoint or not priv or not pub:
        return None

    if ":" in endpoint:
        host_part, port_part = endpoint.rsplit(":", 1)
        host = host_part.strip("[]")
        port = parse_port(port_part)
    else:
        host = endpoint
        port = 0

    if not host.strip() or not (1 <= port <= 65535):
        return None

    mtu_raw = iface.get("mtu", "")
    mtu = int(mtu_raw) if mtu_raw.isdigit() else DEFAULT_WG_MTU
    return Profile(
        type=ProfileType.WIREGUARD,
        server=host,
        server_port=port,
        wg_secret_key=priv,
        wg_local_address=iface.get("address", DEFAULT_WG_ADDRESS),
        wg_mtu=mtu,
        public_key=pub,
        wg_preshared_key=peer.get("presharedkey", ""),
        wg_reserved=peer.get("reserved", "0,0,0"),
    ).with_link_key()


def endpoint_of(profile: Profile) -> str:
    return f"{ipv6_brackets(profile.server)}:{profile.server_port}"


def _is_valid_profile(p: Profile) -> bool:
    if not p.server.strip() or not (1 <= p.server_port <= 65535):
        return False
    if p.type in (ProfileType.VMESS, ProfileType.VLESS, ProfileType.TROJAN):
        return bool(p.password.strip())
    if p.type == ProfileType.WIREGUARD:
        return bool(p.wg_secret_key.strip() and p.public_key.strip())
    if p.type == ProfileType.SHADOWSOCKS:
        return bool(p.method.strip() and p.password != "")
    return True


def _fragment(uri: ParsedUri) -> str:
    return decode_uri_component(uri.raw_fragment)


def _apply_query_params(profile: Profile, query: dict[str, str]) -> Profile:
    sec = query.get("security", "")
    insecure = any(query.get(k) == "1" for k in ("insecure", "allowInsecure", "allow_insecure"))
    return replace(
        profile,
        network=query.get("type") or "tcp",
        header_type=query.get("headerType", ""),
        host=query.get("host", ""),
        path=query.get("path", ""),
        seed=query.get("seed", ""),
        mode=query.get("mode", ""),
        service_name=query.get("serviceName", ""),
        authority=query.get("authority", ""),
        xhttp_extra=query.get("extra"),
        security=sec if sec in (TLS, REALITY) else "",
        allow_insecure=insecure,
        sni=query.get("sni", ""),
        fingerprint=query.get("fp", ""),
        alpn=query.get("alpn", ""),
        public_key=query.get("pbk", ""),
        short_id=query.get("sid", ""),
        spider_x=query.get("spx", ""),
        flow=query.get("flow", ""),
    )


def _parse_vmess(link: str) -> Profile | None:
    before_hash = link[len("vmess://") :].split("#", 1)[0]
    if "@" in before_hash:
        uri = parse_uri(link)
        if uri is None:
            return None
        base = Profile(
            type=ProfileType.VMESS,
            remarks=_fragment(uri),
            server=uri.host,
            server_port=uri.port,
            password=uri.user_info,
            method=DEFAULT_VMESS_SECURITY,
        )
        return _apply_query_params(base, query_params(uri))

    decoded = decode_base64_or_empty(link[len("vmess://") :])
    if not decoded:
        return None
    try:
        qr = json.loads(decoded)
    except Exception:
        return None
    if not isinstance(qr, dict):
        return None

    def field(name: str) -> str:
        val = qr.get(name)
        return "" if val is None else str(val)

    add = field("add")
    uid = field("id")
    if not add or not uid:
        return None

    net = field("net") or "tcp"
    profile = Profile(
        type=ProfileType.VMESS,
        remarks=field("ps"),
        server=add,
        server_port=parse_port(qr.get("port")),
        password=uid,
        method=field("scy") or DEFAULT_VMESS_SECURITY,
        network=net,
        header_type=field("type"),
        host=field("host"),
        path=field("path"),
        security=TLS if field("tls") == TLS else "",
        sni=field("sni"),
        alpn=field("alpn"),
        fingerprint=field("fp"),
        allow_insecure=any(
            str(qr.get(k) or "").lower() in ("1", "true") or qr.get(k) in (1, True)
            for k in ("insecure", "allowInsecure", "allow_insecure")
        ),
    )
    if net in ("kcp", "mkcp"):
        profile = replace(profile, seed=field("path"))
    elif net == "grpc":
        profile = replace(
            profile, mode=field("type"), service_name=field("path"), authority=field("host")
        )
    return profile


def _parse_vless(link: str) -> Profile | None:
    uri = parse_uri(link)
    if uri is None:
        return None
    query = query_params(uri)
    base = Profile(
        type=ProfileType.VLESS,
        remarks=_fragment(uri),
        server=uri.host,
        server_port=uri.port,
        password=uri.user_info,
        method=query.get("encryption") or "none",
    )
    return _apply_query_params(base, query)


def _parse_trojan(link: str) -> Profile | None:
    uri = parse_uri(link)
    if uri is None:
        return None
    base = Profile(
        type=ProfileType.TROJAN,
        remarks=_fragment(uri),
        server=uri.host,
        server_port=uri.port,
        password=uri.user_info,
    )
    if not uri.raw_query:
        return replace(base, network="tcp", security=TLS)
    query = query_params(uri)
    return replace(_apply_query_params(base, query), security=query.get("security") or TLS)


def _parse_shadowsocks(link: str) -> Profile | None:
    return _parse_ss_sip002(link) or _parse_ss_legacy(link)


def _apply_ss_plugin(profile: Profile, query: dict[str, str]) -> Profile:
    plugin = query.get("plugin", "")
    if "obfs=http" in plugin:
        pairs = {}
        for item in plugin.split(";"):
            if "=" in item:
                k, v = item.split("=", 1)
                pairs[k] = v
        return replace(
            profile, network="tcp", header_type="http", host=pairs.get("obfs-host", "")
        )
    return profile


def _parse_ss_sip002(link: str) -> Profile | None:
    uri = parse_uri(link)
    if uri is None or not uri.host or uri.port <= 0 or not uri.raw_user_info:
        return None
    raw_info = uri.raw_user_info
    if ":" in raw_info:
        method_raw, pass_raw = raw_info.split(":", 1)
        parts = [decode_uri_component(method_raw), decode_uri_component(pass_raw)]
    else:
        decoded = decode_base64_or_empty(decode_uri_component(raw_info))
        if ":" not in decoded:
            return None
        parts = decoded.split(":", 1)
    if len(parts) != 2 or not parts[0].strip():
        return None

    profile = Profile(
        type=ProfileType.SHADOWSOCKS,
        remarks=_fragment(uri),
        server=uri.host,
        server_port=uri.port,
        method=parts[0].lower(),
        password=parts[1],
    )
    return _apply_ss_plugin(profile, query_params(uri))


def _parse_ss_legacy(link: str) -> Profile | None:
    body = link[len("ss://") :]
    remarks = ""
    if "#" in body:
        body, frag = body.split("#", 1)
        remarks = decode_uri_component(frag)
    query: dict[str, str] = {}
    if "?" in body:
        body, raw_q = body.split("?", 1)
        for pair in raw_q.split("&"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                query[k] = decode_uri_component(v)
    if "@" in body:
        user_part, host_part = body.split("@", 1)
        body = decode_base64_or_empty(user_part) + "@" + host_part
    else:
        body = decode_base64_or_empty(body)
    m = _LEGACY_SS_RE.match(body)
    if not m:
        return None
    profile = Profile(
        type=ProfileType.SHADOWSOCKS,
        remarks=remarks,
        server=m.group(3).strip("[]"),
        server_port=parse_port(m.group(4)),
        password=m.group(2),
        method=m.group(1).lower(),
    )
    return _apply_ss_plugin(profile, query)


def _parse_socks(link: str) -> Profile | None:
    uri = parse_uri(link)
    if uri is None or not uri.host or uri.port <= 0:
        return None
    username = ""
    password = ""
    if ":" in uri.raw_user_info:
        u_raw, p_raw = uri.raw_user_info.split(":", 1)
        username = decode_uri_component(u_raw)
        password = decode_uri_component(p_raw)
    return Profile(
        type=ProfileType.SOCKS,
        remarks=_fragment(uri),
        server=uri.host,
        server_port=uri.port,
        username=username,
        password=password,
    )


def _parse_hysteria2(link: str) -> Profile | None:
    uri = parse_uri(link)
    if uri is None:
        return None
    base = Profile(
        type=ProfileType.HYSTERIA2,
        remarks=_fragment(uri),
        server=uri.host,
        server_port=443 if uri.port == -1 else uri.port,
        password=uri.user_info,
        security=TLS,
        network="hysteria",
    )
    if not uri.raw_query:
        return base
    query = query_params(uri)
    return replace(
        _apply_query_params(base, query),
        network="hysteria",
        security=query.get("security") or TLS,
        obfs_password=query.get("obfs-password", ""),
        port_hopping=query.get("mport", ""),
        port_hopping_interval=query.get("mportinterval", ""),
    )


def _parse_wireguard_uri(link: str) -> Profile | None:
    uri = parse_uri(link)
    if uri is None or not uri.raw_query:
        return None
    query = query_params(uri)
    mtu_raw = query.get("mtu", "")
    mtu = int(mtu_raw) if mtu_raw.isdigit() else DEFAULT_WG_MTU
    return Profile(
        type=ProfileType.WIREGUARD,
        remarks=_fragment(uri),
        server=uri.host,
        server_port=uri.port,
        wg_secret_key=uri.user_info,
        wg_local_address=query.get("address") or DEFAULT_WG_ADDRESS,
        public_key=query.get("publickey", ""),
        wg_preshared_key=query.get("presharedkey", ""),
        wg_mtu=mtu,
        wg_reserved=query.get("reserved") or "0,0,0",
    )
