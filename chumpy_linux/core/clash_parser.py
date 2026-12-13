"""Clash YAML proxy and inline routing parser."""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import replace

import yaml

from .models import Profile, ProfileType

_PROXIES_KEY_RE = re.compile(r"""(?m)^[ \t]*(?:proxies|"proxies"|'proxies')[ \t]*:""")
_DOMAIN_RE = re.compile(r"[A-Za-z0-9_.-]+")
_SITE_RE = re.compile(r"[A-Za-z0-9_-]+(?:@[A-Za-z0-9_-]+)?")
_PORT_RE = re.compile(r"[0-9]{1,5}(?:-[0-9]{1,5})?")

_HTTP_FIELDS = frozenset(
    {
        "name",
        "type",
        "server",
        "port",
        "username",
        "password",
        "headers",
        "tls",
        "sni",
        "servername",
        "skip-cert-verify",
        "alpn",
    }
)


def parse_clash_yaml(body: str) -> list[Profile] | None:
    """Parse Clash YAML proxies & rules; returns None if not a Clash YAML document."""
    if not _PROXIES_KEY_RE.search(body):
        return None
    try:
        root = yaml.safe_load(body.strip().lstrip("\ufeff"))
    except Exception:
        return None
    if not isinstance(root, dict):
        return None
    proxies = root.get("proxies")
    if not isinstance(proxies, list):
        return None

    parsed: list[Profile] = []
    for entry in proxies:
        if isinstance(entry, dict):
            prof = _proxy_to_profile(entry)
            if prof is not None:
                parsed.append(prof)
    if not parsed:
        return None

    rules = _parse_clash_rules(root, {p.remarks for p in parsed})
    seen: set[str] = set()
    out: list[Profile] = []
    for p in parsed:
        key = p.compute_link_key()
        if key not in seen:
            seen.add(key)
            out.append(replace(p, routing_rules=rules, link_key=key))
    return out


def _as_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _proxy_to_profile(proxy: dict) -> Profile | None:
    ptype_raw = str(proxy.get("type") or "").lower()
    type_map = {
        "vless": ProfileType.VLESS,
        "vmess": ProfileType.VMESS,
        "trojan": ProfileType.TROJAN,
        "ss": ProfileType.SHADOWSOCKS,
        "shadowsocks": ProfileType.SHADOWSOCKS,
        "socks5": ProfileType.SOCKS,
        "socks": ProfileType.SOCKS,
        "http": ProfileType.HTTP,
        "hysteria2": ProfileType.HYSTERIA2,
        "hy2": ProfileType.HYSTERIA2,
    }
    ptype = type_map.get(ptype_raw)
    if ptype is None:
        return None

    server = proxy.get("server")
    if not isinstance(server, str) or not server.strip():
        return None
    try:
        port = int(proxy.get("port"))
    except (TypeError, ValueError):
        return None
    if not (1 <= port <= 65535):
        return None

    base = Profile(
        type=ptype,
        remarks=_as_str(proxy.get("name")),
        server=server,
        server_port=port,
    )

    if ptype == ProfileType.VLESS:
        uid = proxy.get("uuid")
        if not isinstance(uid, str) or not uid.strip():
            return None
        base = replace(base, password=uid, method="none", flow=_as_str(proxy.get("flow")))
    elif ptype == ProfileType.VMESS:
        uid = proxy.get("uuid")
        if not isinstance(uid, str) or not uid.strip():
            return None
        base = replace(base, password=uid, method=_as_str(proxy.get("cipher")) or "auto")
    elif ptype == ProfileType.TROJAN:
        pw = proxy.get("password")
        if not isinstance(pw, str) or not pw.strip():
            return None
        base = replace(base, password=pw)
    elif ptype == ProfileType.SHADOWSOCKS:
        method = _as_str(proxy.get("cipher"))
        pw = _as_str(proxy.get("password"))
        if not method.strip() or pw == "":
            return None
        base = replace(base, method=method, password=pw)
    elif ptype in (ProfileType.SOCKS, ProfileType.HTTP):
        user = _as_str(proxy.get("username"))
        pw = _as_str(proxy.get("password"))
        if ptype == ProfileType.HTTP:
            headers = proxy.get("headers")
            if headers not in (None, "", {}):
                return None
            if any(k not in _HTTP_FIELDS for k in proxy):
                return None
            if proxy.get("tls") is not None and _as_str(proxy.get("tls")).lower() not in (
                "true",
                "false",
            ):
                return None
            if proxy.get("skip-cert-verify") is not None and _as_str(
                proxy.get("skip-cert-verify")
            ).lower() != "false":
                return None
            if not user and pw:
                return None
        base = replace(base, username=user, password=pw)
    elif ptype == ProfileType.HYSTERIA2:
        pw = proxy.get("password")
        if not isinstance(pw, str) or not pw.strip():
            return None
        base = replace(
            base,
            password=pw,
            obfs_password=_as_str(proxy.get("obfs-password")),
            port_hopping=_as_str(proxy.get("ports")),
            port_hopping_interval=_as_str(proxy.get("hop-interval")),
        )

    net_raw = proxy.get("network")
    if ptype == ProfileType.HYSTERIA2:
        network = "hysteria"
    elif net_raw in ("ws", "websocket", "grpc", "httpupgrade", "kcp", "mkcp"):
        network = str(net_raw)
    elif net_raw in ("h2", "http"):
        network = "http"
    elif net_raw in (None, "", "tcp"):
        network = "tcp"
    else:
        return None

    reality = proxy.get("reality-opts")
    if not isinstance(reality, dict):
        reality = None
    if reality is not None:
        security = "reality"
    elif ptype in (ProfileType.HYSTERIA2, ProfileType.TROJAN) or _as_str(proxy.get("tls")).lower() == "true":
        security = "tls"
    else:
        security = ""

    alpn_raw = proxy.get("alpn")
    alpn = ",".join(str(x) for x in alpn_raw) if isinstance(alpn_raw, list) else ""
    result = replace(
        base,
        network=network,
        security=security,
        sni=_as_str(proxy.get("servername") or proxy.get("sni")),
        fingerprint=_as_str(proxy.get("client-fingerprint")),
        alpn=alpn,
        allow_insecure=_as_str(proxy.get("skip-cert-verify")).lower() == "true",
        public_key=_as_str(reality.get("public-key")) if reality else "",
        short_id=_as_str(reality.get("short-id")) if reality else "",
    )

    if network in ("ws", "websocket"):
        ws = proxy.get("ws-opts")
        if isinstance(ws, dict):
            result = replace(
                result,
                path=_as_str(ws.get("path")),
                host=_host_of(ws.get("headers")),
            )
    elif network == "grpc":
        grpc = proxy.get("grpc-opts")
        if isinstance(grpc, dict):
            result = replace(result, service_name=_as_str(grpc.get("grpc-service-name")))
    return result.with_link_key()


def _host_of(headers) -> str:
    if headers is None:
        return ""
    if isinstance(headers, dict):
        val = headers.get("Host") or headers.get("host")
        return _host_of(val) if val is not None else ""
    if isinstance(headers, list):
        return ",".join(str(x) for x in headers)
    return str(headers)


def _parse_clash_rules(config: dict, proxy_names: set[str]) -> str:
    mode = config.get("mode")
    if isinstance(mode, str) and mode.lower() != "rule":
        return ""
    entries = config.get("rules")
    if not isinstance(entries, list):
        return ""
    groups = {
        str(g.get("name"))
        for g in (config.get("proxy-groups") or [])
        if isinstance(g, dict) and isinstance(g.get("name"), str)
    }
    proxy_targets = proxy_names | groups | {"PROXY"}
    rules: list[dict] = []

    for entry in entries:
        if not isinstance(entry, str):
            break
        parts = [p.strip() for p in entry.split(",")]
        rtype = parts[0].upper()
        if rtype == "PROCESS-NAME":
            continue
        catch_all = rtype == "MATCH"
        target = parts[1] if catch_all and len(parts) > 1 else (parts[2] if len(parts) > 2 else None)
        if target is None:
            break
        if target == "DIRECT":
            outbound = "direct"
        elif target in ("REJECT", "REJECT-DROP"):
            outbound = "block"
        elif target in proxy_targets:
            outbound = "proxy"
        else:
            break

        expected = 2 if catch_all else 3
        has_no_resolve = (
            rtype in ("IP-CIDR", "IP-CIDR6", "GEOIP")
            and len(parts) == expected + 1
            and parts[-1] == "no-resolve"
        )
        if len(parts) != expected and not has_no_resolve:
            break

        matched = _clash_matcher(rtype, "" if catch_all else parts[1])
        if matched is None:
            break
        field_name, value = matched
        rule_obj: dict = {"type": "field", "outboundTag": outbound}
        if field_name in ("domain", "ip", "source"):
            rule_obj[field_name] = [value]
        else:
            rule_obj[field_name] = value
        rules.append(rule_obj)
        if catch_all:
            break

    return json.dumps(rules) if rules else ""


def _clash_matcher(rtype: str, value: str) -> tuple[str, str] | None:
    if rtype == "DOMAIN" and _DOMAIN_RE.fullmatch(value):
        return "domain", f"full:{value}"
    if rtype == "DOMAIN-SUFFIX" and _DOMAIN_RE.fullmatch(value):
        return "domain", f"domain:{value}"
    if rtype == "DOMAIN-KEYWORD" and _DOMAIN_RE.fullmatch(value):
        return "domain", f"keyword:{value}"
    if rtype == "GEOSITE" and _SITE_RE.fullmatch(value):
        return "domain", f"geosite:{value}"
    if rtype in ("GEOIP", "SRC-GEOIP") and value.lower() in ("ru", "private"):
        return ("ip" if rtype == "GEOIP" else "source"), f"geoip:{value}"
    if rtype in ("IP-CIDR", "IP-CIDR6", "SRC-IP-CIDR") and _valid_cidr(value):
        return ("source" if rtype == "SRC-IP-CIDR" else "ip"), value
    if rtype in ("DST-PORT", "SRC-PORT") and _valid_port(value):
        return ("port" if rtype == "DST-PORT" else "sourcePort"), value
    if rtype == "NETWORK" and value.lower() in ("tcp", "udp"):
        return "network", value.lower()
    if rtype == "MATCH":
        return "network", "tcp,udp"
    return None


def _valid_cidr(value: str) -> bool:
    try:
        ipaddress.ip_network(value, strict=False)
        return "/" in value
    except ValueError:
        return False


def _valid_port(value: str) -> bool:
    if not _PORT_RE.fullmatch(value):
        return False
    parts = value.split("-", 1)
    start = int(parts[0])
    end = int(parts[1]) if len(parts) > 1 else start
    return 1 <= start <= 65535 and start <= end <= 65535
