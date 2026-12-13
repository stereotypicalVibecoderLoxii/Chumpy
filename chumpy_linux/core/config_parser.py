"""Parsers for raw Xray JSON configs, Sing-box outbounds, and NaiveProxy markers."""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import replace

from .geodata_sources import from_config as geodata_sources_from_config
from .link_parsers import parse_link
from .link_utils import parse_uri
from .models import Profile, ProfileType

_PROXY_PROTOCOLS = frozenset(
    {"vless", "vmess", "trojan", "shadowsocks", "socks", "http", "hysteria", "wireguard"}
)
_STRATEGIES = frozenset({"random", "roundrobin", "leastping", "leastload"})

_SINGBOX_TLS_FIELDS = frozenset(
    {"enabled", "server_name", "insecure", "alpn", "utls", "reality", "certificate"}
)
_SINGBOX_ENDPOINT_FIELDS = frozenset({"type", "tag", "server", "server_port", "detour"})
_SINGBOX_TROJAN_FIELDS = _SINGBOX_ENDPOINT_FIELDS | {
    "password",
    "tls",
    "transport",
    "multiplex",
    "network",
}
_SINGBOX_SS_FIELDS = _SINGBOX_ENDPOINT_FIELDS | {
    "method",
    "password",
    "plugin",
    "plugin_opts",
    "multiplex",
    "network",
    "udp_over_tcp",
}
_SINGBOX_SOCKS_FIELDS = _SINGBOX_ENDPOINT_FIELDS | {
    "version",
    "username",
    "password",
    "network",
    "udp_over_tcp",
}
_SINGBOX_SS_METHODS = frozenset(
    {
        "aes-128-gcm",
        "aes-256-gcm",
        "chacha20-ietf-poly1305",
        "xchacha20-ietf-poly1305",
        "2022-blake3-aes-128-gcm",
        "2022-blake3-aes-256-gcm",
        "2022-blake3-chacha20-poly1305",
    }
)


def parse_lenient_json(text: str):
    """Parse JSON allowing // comments, /* */ comments, and trailing commas."""
    stripped = _strip_json_comments_and_trailing_commas(text)
    return json.loads(stripped)


def _strip_json_comments_and_trailing_commas(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    escaped = False

    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            i += 1
            continue

        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1

    # Remove trailing commas before } or ] outside strings.
    cleaned = "".join(out)
    res: list[str] = []
    in_str = False
    escaped = False
    j = 0
    m = len(cleaned)
    while j < m:
        ch = cleaned[j]
        if in_str:
            res.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            j += 1
            continue
        if ch == '"':
            in_str = True
            res.append(ch)
            j += 1
        elif ch == ",":
            k = j + 1
            while k < m and cleaned[k].isspace():
                k += 1
            if k < m and cleaned[k] in ("}", "]"):
                j += 1
                continue
            res.append(ch)
            j += 1
        else:
            res.append(ch)
            j += 1
    return "".join(res)


def parse_raw_configs(body: str) -> list[Profile] | None:
    """Parse Xray JSON / Sing-box JSON / NaiveProxy JSON configs; None if not JSON."""
    trimmed = body.strip().lstrip("\ufeff").strip()
    if not trimmed.startswith(("[", "{", "//", "/*")):
        return None
    try:
        root = parse_lenient_json(trimmed)
    except Exception:
        return None

    if isinstance(root, list) and not any(isinstance(item, dict) for item in root):
        return [p for item in root if isinstance(item, str) for p in [parse_link(item)] if p]

    if isinstance(root, list):
        configs = [item for item in root if isinstance(item, dict)]
        if not configs:
            return None
    elif isinstance(root, dict):
        configs = [root]
    else:
        return None

    naive_profiles = [p for c in configs for p in [_parse_naive(c)] if p is not None]
    if not any(isinstance(c.get("outbounds"), list) for c in configs):
        return naive_profiles or None

    singbox_profiles = [p for c in configs for p in _parse_singbox_outbounds(c)]
    bundles = []
    for c in configs:
        proxies = [
            ob
            for ob in (c.get("outbounds") or [])
            if isinstance(ob, dict) and ob.get("protocol") in _PROXY_PROTOCOLS
        ]
        entries: list[tuple[str, Profile]] = []
        for ob in proxies:
            prof = _outbound_to_profile(ob)
            if prof is not None:
                entries.append((str(ob.get("tag") or ""), prof))
        bal_specs = (
            [
                b
                for b in (c.get("routing") or {}).get("balancers", [])
                if isinstance(b, dict)
            ]
            if isinstance(c.get("routing"), dict)
            else []
        )
        prefix = str(c.get("remarks") or "").strip()
        bundles.append(
            {
                "prefix": prefix,
                "entries": entries,
                "balancers": bal_specs,
                "routing_rules": _routing_rules_of(c),
                "geodata_sources": geodata_sources_from_config(c),
            }
        )

    seen_balancers: set[str] = set()
    emitted: dict[str, int] = {}
    profiles: list[Profile] = []

    for b in bundles:
        bals = _balancers_of(b)
        for bal in bals:
            k = bal.compute_link_key()
            if k not in seen_balancers:
                seen_balancers.add(k)
                profiles.append(
                    replace(
                        bal,
                        routing_rules=b["routing_rules"],
                        geodata_sources=b["geodata_sources"],
                        link_key=k,
                    )
                )
        internal = bool(bals)
        single = len(b["entries"]) == 1
        for tag, prof in b["entries"]:
            key = prof.compute_link_key()
            idx = emitted.get(key)
            if idx is None:
                if single:
                    name = b["prefix"] or tag
                elif b["prefix"] and tag:
                    name = f"{b['prefix']} {tag}"
                else:
                    name = tag
                emitted[key] = len(profiles)
                profiles.append(
                    replace(
                        prof,
                        remarks=name,
                        routing_rules=b["routing_rules"],
                        geodata_sources=b["geodata_sources"],
                        hidden=internal,
                        link_key=key,
                    )
                )
            elif not internal:
                filed = profiles[idx]
                if filed.hidden:
                    profiles[idx] = replace(
                        filed,
                        hidden=False,
                        remarks=b["prefix"] or tag,
                        routing_rules=b["routing_rules"],
                        geodata_sources=b["geodata_sources"],
                    )
                elif single and b["prefix"] and (
                    filed.remarks != b["prefix"]
                    or filed.routing_rules != b["routing_rules"]
                    or filed.geodata_sources != b["geodata_sources"]
                ):
                    profiles.append(
                        replace(
                            prof,
                            remarks=b["prefix"],
                            routing_rules=b["routing_rules"],
                            geodata_sources=b["geodata_sources"],
                            link_key=key,
                        )
                    )

    combined = profiles + singbox_profiles + naive_profiles
    return combined or None


def _parse_naive(config: dict) -> Profile | None:
    listen = str(config.get("listen") or "").strip()
    proxy = str(config.get("proxy") or "").strip()
    if not listen.lower().startswith("socks://") or not proxy.lower().startswith(
        ("https://", "quic://")
    ):
        return None
    uri = parse_uri(proxy)
    if uri is None or not uri.host:
        return None
    port = 443 if uri.port == -1 else uri.port
    if not (1 <= port <= 65535):
        return None
    return Profile(
        type=ProfileType.NAIVE,
        remarks=f"NaiveProxy · {uri.host}",
        server=uri.host,
        server_port=port,
        security="tls",
    ).with_link_key()


def _balancers_of(bundle: dict) -> list[Profile]:
    entries = bundle["entries"]
    specs = bundle["balancers"]
    if not entries or not specs:
        return []
    multiple = len(specs) >= 2
    out: list[Profile] = []
    for spec in specs:
        selector = [str(x) for x in (spec.get("selector") or []) if isinstance(x, str)]
        fallback_tag = str(spec.get("fallbackTag") or "").strip()
        if not selector and not fallback_tag:
            continue
        members: list[tuple[str, Profile]] = []
        member_ids: set[int] = set()
        for tag, prof in entries:
            if any(s and tag.startswith(s) for s in selector) and id(prof) not in member_ids:
                members.append((tag, prof))
                member_ids.add(id(prof))
        if len(members) < 2 and fallback_tag:
            for tag, prof in entries:
                if tag == fallback_tag and id(prof) not in member_ids:
                    members.append((tag, prof))
                    member_ids.add(id(prof))
        if len(members) < 2:
            continue

        tag_name = str(spec.get("tag") or "").strip()
        short = tag_name.removesuffix("_Balancer").removesuffix("Balancer") or tag_name or "Balancer"
        if bundle["prefix"] and multiple:
            name = f"{bundle['prefix']} ({short})"
        elif bundle["prefix"]:
            name = bundle["prefix"]
        else:
            name = short
        strat = str((spec.get("strategy") or {}).get("type") or "").strip().lower()
        if strat not in _STRATEGIES:
            strat = "random"
        out.append(
            Profile(
                type=ProfileType.BALANCER,
                remarks=name,
                balancer_strategy=strat,
                balancer_members="\n".join(m.compute_link_key() for _, m in members),
            ).with_link_key()
        )
    return out


def _outbound_to_profile(ob: dict) -> Profile | None:
    proto_map = {
        "vless": ProfileType.VLESS,
        "vmess": ProfileType.VMESS,
        "trojan": ProfileType.TROJAN,
        "shadowsocks": ProfileType.SHADOWSOCKS,
        "socks": ProfileType.SOCKS,
        "http": ProfileType.HTTP,
        "hysteria": ProfileType.HYSTERIA2,
        "wireguard": ProfileType.WIREGUARD,
    }
    ptype = proto_map.get(str(ob.get("protocol") or ""))
    if ptype is None:
        return None
    settings = ob.get("settings") if isinstance(ob.get("settings"), dict) else {}

    if ptype == ProfileType.WIREGUARD:
        peers = settings.get("peers") or []
        if not isinstance(peers, list) or len(peers) != 1 or not isinstance(peers[0], dict):
            return None
        peer = peers[0]
        endpoint = str(peer.get("endpoint") or "")
        if ":" not in endpoint:
            return None
        host_p, port_p = endpoint.rsplit(":", 1)
        host = host_p.strip("[]")
        try:
            port = int(port_p)
        except ValueError:
            return None
        secret = str(settings.get("secretKey") or "")
        pub = str(peer.get("publicKey") or "")
        if not host.strip() or not (1 <= port <= 65535) or not secret.strip() or not pub.strip():
            return None
        addr = settings.get("address") or []
        res = settings.get("reserved") or []
        return Profile(
            type=ptype,
            remarks=str(ob.get("tag") or ""),
            server=host,
            server_port=port,
            wg_secret_key=secret,
            public_key=pub,
            wg_preshared_key=str(peer.get("preSharedKey") or ""),
            wg_local_address=",".join(str(x) for x in addr) if isinstance(addr, list) else "",
            wg_mtu=int(settings.get("mtu") or 1420),
            wg_reserved=",".join(str(x) for x in res) if isinstance(res, list) else "",
        ).with_link_key()

    if ptype == ProfileType.HTTP and not _can_import_http(ob, settings):
        return None

    ep = None
    for key in ("vnext", "servers"):
        lst = settings.get(key)
        if isinstance(lst, list) and lst and isinstance(lst[0], dict):
            ep = lst[0]
            break
    user = None
    if ep and isinstance(ep.get("users"), list) and ep["users"] and isinstance(ep["users"][0], dict):
        user = ep["users"][0]

    server = str((ep or {}).get("address") or settings.get("address") or "")
    try:
        port = int((ep or {}).get("port") or settings.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if not server.strip() or not (1 <= port <= 65535):
        return None

    prof = Profile(
        type=ptype,
        remarks=str(ob.get("tag") or ""),
        server=server,
        server_port=port,
    )
    if ptype == ProfileType.VLESS:
        uid = str((user or {}).get("id") or settings.get("id") or "")
        if not uid.strip():
            return None
        prof = replace(
            prof,
            password=uid,
            method=str((user or {}).get("encryption") or settings.get("encryption") or "none"),
            flow=str((user or {}).get("flow") or settings.get("flow") or ""),
        )
    elif ptype == ProfileType.VMESS:
        uid = str((user or {}).get("id") or settings.get("id") or "")
        if not uid.strip():
            return None
        prof = replace(
            prof,
            password=uid,
            method=str((user or {}).get("security") or settings.get("security") or "auto"),
            flow=str((user or {}).get("flow") or settings.get("flow") or ""),
        )
    elif ptype == ProfileType.TROJAN:
        pw = str((ep or {}).get("password") or settings.get("password") or "")
        if not pw.strip():
            return None
        prof = replace(
            prof,
            password=pw,
            flow=str((ep or {}).get("flow") or settings.get("flow") or ""),
        )
    elif ptype == ProfileType.SHADOWSOCKS:
        method = str((ep or {}).get("method") or settings.get("method") or "")
        pw = str((ep or {}).get("password") or settings.get("password") or "")
        if not method.strip() or pw == "":
            return None
        prof = replace(prof, method=method, password=pw)
    elif ptype in (ProfileType.SOCKS, ProfileType.HTTP):
        uname = str((user or {}).get("user") or settings.get("user") or "")
        pw = str((user or {}).get("pass") or settings.get("pass") or "")
        if ptype == ProfileType.HTTP and not uname and pw:
            return None
        prof = replace(prof, username=uname, password=pw)
    elif ptype == ProfileType.HYSTERIA2:
        stream = ob.get("streamSettings") if isinstance(ob.get("streamSettings"), dict) else None
        hy = stream.get("hysteriaSettings") if stream and isinstance(stream.get("hysteriaSettings"), dict) else None
        if hy is None or settings.get("version") != 2 or hy.get("version") != 2:
            return None
        auth = hy.get("auth")
        if not isinstance(auth, str):
            return None
        obfs_pw = ""
        hopping = ""
        hop_int = ""
        fm = stream.get("finalmask") if isinstance(stream.get("finalmask"), dict) else {}
        for mask in (fm.get("udp") or []):
            if not isinstance(mask, dict):
                continue
            ms = mask.get("settings") if isinstance(mask.get("settings"), dict) else {}
            if mask.get("type") == "salamander":
                obfs_pw = str(ms.get("password") or "")
            elif mask.get("type") == "udphop":
                hopping = str(ms.get("remotePorts") or "")
                hop_int = str(ms.get("interval") or "")
        prof = replace(
            prof,
            password=auth,
            obfs_password=obfs_pw,
            port_hopping=hopping,
            port_hopping_interval=hop_int,
        )

    stream = ob.get("streamSettings") if isinstance(ob.get("streamSettings"), dict) else None
    prof = _apply_xray_stream(prof, stream)
    if ptype == ProfileType.HYSTERIA2:
        prof = replace(prof, network="hysteria")
    return prof.with_link_key()


def _can_import_http(ob: dict, settings: dict) -> bool:
    if any(k not in ("tag", "protocol", "settings", "streamSettings") for k in ob):
        return False
    headers = settings.get("headers")
    if headers is not None and (not isinstance(headers, dict) or len(headers) > 0):
        return False
    if "address" not in settings:
        servers = settings.get("servers")
        if not isinstance(servers, list) or len(servers) != 1 or not isinstance(servers[0], dict):
            return False
        users = servers[0].get("users")
        if users is not None and (
            not isinstance(users, list) or len(users) > 1 or any(not isinstance(u, dict) for u in users)
        ):
            return False
    elif "servers" in settings:
        return False
    if "vnext" in settings:
        return False
    stream = ob.get("streamSettings")
    if stream is None:
        return True
    if not isinstance(stream, dict) or any(
        k not in ("network", "security", "tlsSettings") for k in stream
    ):
        return False
    if (stream.get("network") or "") not in ("", "tcp", "raw"):
        return False
    if (stream.get("security") or "") not in ("", "none", "tls"):
        return False
    tls = stream.get("tlsSettings")
    if tls is None:
        return True
    return (
        isinstance(tls, dict)
        and all(k in ("serverName", "alpn", "fingerprint", "allowInsecure") for k in tls)
        and tls.get("allowInsecure") in (None, False)
    )


def _apply_xray_stream(prof: Profile, stream: dict | None) -> Profile:
    if stream is None:
        return prof
    net = str(stream.get("network") or "tcp") or "tcp"
    sec_decl = str(stream.get("security") or "")
    sec = sec_decl if sec_decl in ("tls", "reality") else ""
    out = replace(prof, network=net, security=sec)

    sec_obj = stream.get("realitySettings" if sec == "reality" else "tlsSettings")
    if isinstance(sec_obj, dict):
        alpn = sec_obj.get("alpn")
        out = replace(
            out,
            sni=str(sec_obj.get("serverName") or ""),
            fingerprint=str(sec_obj.get("fingerprint") or ""),
            alpn=",".join(str(x) for x in alpn) if isinstance(alpn, list) else "",
            allow_insecure=(sec == "tls" and bool(sec_obj.get("allowInsecure") is True)),
        )
        if sec == "reality":
            out = replace(
                out,
                public_key=str(sec_obj.get("publicKey") or ""),
                short_id=str(sec_obj.get("shortId") or ""),
                spider_x=str(sec_obj.get("spiderX") or ""),
            )

    if net in ("tcp", "raw"):
        hdr = (stream.get("tcpSettings") or {}).get("header") if isinstance(stream.get("tcpSettings"), dict) else None
        if isinstance(hdr, dict) and hdr.get("type") == "http":
            req = hdr.get("request") if isinstance(hdr.get("request"), dict) else {}
            host_list = (req.get("headers") or {}).get("Host") if isinstance(req.get("headers"), dict) else None
            path_list = req.get("path")
            out = replace(
                out,
                header_type="http",
                host=",".join(str(x) for x in host_list) if isinstance(host_list, list) else "",
                path=str(path_list[0]) if isinstance(path_list, list) and path_list else "",
            )
    elif net in ("kcp", "mkcp"):
        kcp = stream.get("kcpSettings")
        if isinstance(kcp, dict):
            hdr_type = (kcp.get("header") or {}).get("type") if isinstance(kcp.get("header"), dict) else ""
            out = replace(out, header_type=str(hdr_type or ""), seed=str(kcp.get("seed") or ""))
    elif net in ("ws", "websocket"):
        ws = stream.get("wsSettings")
        if isinstance(ws, dict):
            hdrs = ws.get("headers") if isinstance(ws.get("headers"), dict) else {}
            host = ws.get("host") or hdrs.get("Host") or hdrs.get("host") or ""
            out = replace(out, path=str(ws.get("path") or ""), host=str(host))
    elif net == "httpupgrade":
        up = stream.get("httpupgradeSettings")
        if isinstance(up, dict):
            out = replace(out, path=str(up.get("path") or ""), host=str(up.get("host") or ""))
    elif net == "grpc":
        grpc = stream.get("grpcSettings")
        if isinstance(grpc, dict):
            out = replace(
                out,
                service_name=str(grpc.get("serviceName") or ""),
                authority=str(grpc.get("authority") or ""),
                mode="multi" if grpc.get("multiMode") is True else "",
            )
    elif net in ("xhttp", "splithttp"):
        xh = stream.get("xhttpSettings")
        if isinstance(xh, dict):
            extra = xh.get("extra")
            out = replace(
                out,
                host=str(xh.get("host") or ""),
                path=str(xh.get("path") or ""),
                mode=str(xh.get("mode") or ""),
                xhttp_extra=json.dumps(extra) if isinstance(extra, dict) else None,
            )
    return out


def _routing_rules_of(config: dict) -> str:
    targets: dict[str, str] = {}
    for ob in config.get("outbounds") or []:
        if not isinstance(ob, dict):
            continue
        tag = str(ob.get("tag") or "")
        proto = ob.get("protocol")
        if proto == "freedom":
            targets[tag] = "direct"
        elif proto == "blackhole":
            targets[tag] = "block"
        else:
            targets[tag] = tag

    routing = config.get("routing")
    if not isinstance(routing, dict):
        return ""
    raw_rules = routing.get("rules")
    if not isinstance(raw_rules, list):
        return ""

    carried: list[dict] = []
    for rule in raw_rules:
        if not isinstance(rule, dict):
            continue
        rtype = str(rule.get("type") or "").strip().lower()
        if rtype and rtype != "field":
            continue
        ob_target = str(rule.get("outboundTag") or rule.get("outbound") or "").strip() or None
        bal_target = str(rule.get("balancerTag") or "").strip() or None
        if not ob_target and not bal_target:
            continue

        matchers: dict = {"type": "field"}
        for keys, into in (
            (("domain", "domains"), "domain"),
            (("ip", "ips"), "ip"),
            (("source",), "source"),
            (("protocol",), "protocol"),
        ):
            for k in keys:
                val = rule.get(k)
                vals: list[str] = []
                if isinstance(val, list):
                    vals = [str(x).strip() for x in val if isinstance(x, str) and x.strip()]
                elif isinstance(val, str) and val.strip():
                    vals = [val.strip()]
                if vals:
                    matchers[into] = vals
                    break

        for key in ("port", "sourcePort", "attrs"):
            v = rule.get(key)
            if isinstance(v, str) and v.strip():
                matchers[key] = v.strip()

        net = str(rule.get("network") or "").strip().lower()
        if net in ("tcp", "udp"):
            matchers["network"] = net

        if len(matchers) == 1:
            continue
        if ob_target:
            matchers["outboundTag"] = targets.get(ob_target, ob_target)
        else:
            matchers["balancerTag"] = bal_target
        carried.append(matchers)

    return json.dumps(carried) if carried else ""


# ------------------------------------------------------------------ Sing-box


def _parse_singbox_outbounds(config: dict) -> list[Profile]:
    outbounds = config.get("outbounds")
    if not isinstance(outbounds, list):
        return []
    return [
        p
        for ob in outbounds
        if isinstance(ob, dict)
        for p in [_singbox_profile(ob)]
        if p is not None
    ]


def _singbox_profile(ob: dict) -> Profile | None:
    type_map = {
        "vless": ProfileType.VLESS,
        "hysteria2": ProfileType.HYSTERIA2,
        "trojan": ProfileType.TROJAN,
        "shadowsocks": ProfileType.SHADOWSOCKS,
        "socks": ProfileType.SOCKS,
    }
    ptype = type_map.get(ob.get("type"))
    if ptype is None or ob.get("detour"):
        return None
    server = ob.get("server")
    port = ob.get("server_port")
    if not isinstance(server, str) or not server.strip() or not isinstance(port, int) or not (1 <= port <= 65535):
        return None

    if ptype == ProfileType.SOCKS:
        password = str(ob.get("password") or "")
    elif ptype == ProfileType.VLESS:
        raw_uid = ob.get("uuid")
        if not isinstance(raw_uid, str):
            return None
        try:
            norm = str(uuid.UUID(raw_uid))
        except Exception:
            return None
        if norm.lower() != raw_uid.lower():
            return None
        password = norm
    else:
        pw = ob.get("password")
        if not isinstance(pw, str) or not pw:
            return None
        password = pw

    base = Profile(
        type=ptype,
        remarks=str(ob.get("tag") or ""),
        server=server,
        server_port=port,
        password=password,
    )
    secure = _singbox_apply_tls(base, ob.get("tls"))
    if secure is None:
        return None

    if ptype == ProfileType.VLESS:
        flow = str(ob.get("flow") or "")
        if flow not in ("", "xtls-rprx-vision"):
            return None
        mux = ob.get("multiplex")
        if isinstance(mux, dict) and mux.get("enabled") is True:
            return None
        enc = ob.get("packet_encoding")
        if enc is not None and enc != "xudp":
            return None
        return _singbox_apply_transport(
            replace(secure, method="none", flow=flow), ob.get("transport")
        )
    if ptype == ProfileType.HYSTERIA2:
        return _singbox_apply_hysteria(secure, ob)
    if ptype == ProfileType.TROJAN:
        if not _singbox_supports_options(ob, _SINGBOX_TROJAN_FIELDS) or secure.security != "tls" or secure.allow_insecure:
            return None
        tls = ob.get("tls")
        if not isinstance(tls, dict):
            return None
        utls = tls.get("utls")
        if utls is not None and (
            not isinstance(utls, dict) or any(k not in ("enabled", "fingerprint") for k in utls)
        ):
            return None
        if isinstance(utls, dict) and utls.get("enabled") is True and not secure.fingerprint:
            return None
        return _singbox_apply_transport(secure, ob.get("transport"))
    if ptype == ProfileType.SHADOWSOCKS:
        if not _singbox_supports_options(ob, _SINGBOX_SS_FIELDS):
            return None
        if ob.get("plugin") not in (None, "") or ob.get("plugin_opts") not in (None, ""):
            return None
        method = ob.get("method")
        if method not in _SINGBOX_SS_METHODS:
            return None
        return replace(secure, method=method).with_link_key()
    if ptype == ProfileType.SOCKS:
        if not _singbox_supports_options(ob, _SINGBOX_SOCKS_FIELDS):
            return None
        if ob.get("version") not in (None, "", "5"):
            return None
        uname = ob.get("username")
        if uname is not None and not isinstance(uname, str):
            return None
        if ob.get("password") is not None and not isinstance(ob.get("password"), str):
            return None
        username = uname or ""
        if not username and password:
            return None
        return replace(secure, username=username).with_link_key()
    return None


def _singbox_supports_options(ob: dict, allowed: frozenset[str]) -> bool:
    if any(k not in allowed for k in ob):
        return False
    if ob.get("network") not in (None, "") or ob.get("detour") not in (None, ""):
        return False
    mux = ob.get("multiplex")
    if mux is not None and (not isinstance(mux, dict) or mux.get("enabled") is True):
        return False
    uot = ob.get("udp_over_tcp")
    return uot is None or uot is False or (isinstance(uot, dict) and uot.get("enabled") is False)


def _singbox_str_list(val) -> list[str] | None:
    if isinstance(val, list) and all(isinstance(x, str) for x in val):
        return val
    if isinstance(val, str):
        return [val]
    return None


def _singbox_validated_cert(lines: list[str]) -> str | None:
    pem = "\n".join(lines).strip()
    begin = "-----BEGIN CERTIFICATE-----"
    end = "-----END CERTIFICATE-----"
    if len(pem) > 64 * 1024 or not pem.endswith(end):
        return None
    blocks = pem.split(end)[:-1]
    for b in blocks:
        cert = b.strip()
        if not cert.startswith(begin):
            return None
        payload = "".join(cert[len(begin) :].split())
        try:
            der = base64.b64decode(payload, validate=True)
        except Exception:
            return None
        if not der or der[0] != 0x30:
            return None
    return pem


def _singbox_apply_tls(prof: Profile, el) -> Profile | None:
    if el is None:
        return prof
    if not isinstance(el, dict):
        return None
    if el.get("enabled") is not True:
        return prof
    if any(k not in _SINGBOX_TLS_FIELDS for k in el):
        return None
    utls = el.get("utls")
    fp = str(utls.get("fingerprint") or "") if isinstance(utls, dict) and utls.get("enabled") is True else ""
    reality = el.get("reality")
    sni = str(el.get("server_name") or "")
    if isinstance(reality, dict) and reality.get("enabled") is True:
        pk = reality.get("public_key")
        if not isinstance(pk, str) or not pk.strip() or prof.type != ProfileType.VLESS or not fp or "certificate" in el:
            return None
        return replace(
            prof,
            security="reality",
            sni=sni,
            fingerprint=fp,
            public_key=pk,
            short_id=str(reality.get("short_id") or ""),
        )
    cert = None
    if "certificate" in el and el["certificate"] is not None:
        lines = _singbox_str_list(el["certificate"])
        if lines is None:
            return None
        if lines:
            cert = _singbox_validated_cert(lines)
            if cert is None:
                return None
    alpn_list = _singbox_str_list(el.get("alpn")) if el.get("alpn") is not None else []
    if alpn_list is None:
        return None
    return replace(
        prof,
        security="tls",
        sni=sni or prof.server,
        fingerprint=fp,
        alpn=",".join(alpn_list),
        allow_insecure=(el.get("insecure") is True),
        tls_trust_certificate=cert,
    )


def _singbox_apply_transport(prof: Profile, el) -> Profile | None:
    if el is None:
        return prof.with_link_key()
    if not isinstance(el, dict):
        return None
    ttype = el.get("type")
    if ttype in ("ws", "httpupgrade"):
        allowed = {"type", "path", "headers"} if ttype == "ws" else {"type", "path", "headers", "host"}
        if any(k not in allowed for k in el):
            return None
        headers = el.get("headers")
        host_val = ""
        if headers is not None:
            if not isinstance(headers, dict) or any(k.lower() != "host" for k in headers):
                return None
            if headers:
                first = next(iter(headers.values()))
                vals = _singbox_str_list(first)
                if vals is None or len(vals) != 1:
                    return None
                host_val = vals[0]
        return replace(
            prof,
            network=ttype,
            host=str(el.get("host") or host_val),
            path=str(el.get("path") or "/"),
        ).with_link_key()
    if ttype == "grpc":
        if any(k not in ("type", "service_name") for k in el):
            return None
        return replace(prof, network="grpc", service_name=str(el.get("service_name") or "")).with_link_key()
    return None


def _singbox_apply_hysteria(prof: Profile, ob: dict) -> Profile | None:
    if prof.security != "tls" or "server_ports" in ob or "transport" in ob:
        return None
    if ob.get("bbr_profile"):
        return None
    obfs = ob.get("obfs")
    obfs_pw = ""
    if obfs is not None:
        if not isinstance(obfs, dict) or obfs.get("type") != "salamander":
            return None
        pw = obfs.get("password")
        if not isinstance(pw, str) or not pw:
            return None
        obfs_pw = pw
    up = ob.get("up_mbps")
    down = ob.get("down_mbps")
    if up is not None and (not isinstance(up, int) or up < 0):
        return None
    if down is not None and (not isinstance(down, int) or down < 0):
        return None
    return replace(
        prof,
        network="hysteria",
        obfs_password=obfs_pw,
        hysteria_up_mbps=up if up and up > 0 else None,
        hysteria_down_mbps=down if down and down > 0 else None,
    ).with_link_key()
