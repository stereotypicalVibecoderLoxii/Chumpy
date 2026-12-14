"""Xray-core JSON outbound and session configuration builder."""

from __future__ import annotations

import ipaddress
import json
import re

from .geodata_sources import rewrite_rule
from .link_utils import ipv6_brackets
from .models import (
    ConnectionSettings,
    CustomRouteStage,
    CustomRouting,
    Profile,
    ProfileType,
    RoutingMode,
    TunnelMode,
)

PROXY_TAG = "proxy"
DIRECT_TAG = "direct"
DIRECT_NO_ZAPRET_TAG = "direct-no-zapret"
BLOCK_TAG = "block"
SOCKS_TAG = "socks"
HTTP_TAG = "http"
TUN_TAG = "tun"
API_TAG = "api"
DNS_OUT_TAG = "dns-out"
DNS_PROXY_IN_TAG = "dns-proxy-in"
DNS_DIRECT_IN_TAG = "dns-direct-in"
TUN_DNS_PEER_V4 = "172.19.0.2"
BALANCER_TAG = "balancer"
USER_LEVEL = 8
OBSERVATORY_PROBE_INTERVAL = "1m"
ZAPRET_FWMARK = 0x40000000

OBSERVING_STRATEGIES = frozenset({"leastping", "leastload"})


def _compute_routed_ip_blocks() -> tuple[str, ...]:
    nets: list[ipaddress.IPv4Network] = [ipaddress.IPv4Network("0.0.0.0/0")]
    excludes = (
        ipaddress.IPv4Network("0.0.0.0/8"),
        ipaddress.IPv4Network("10.0.0.0/8"),
        ipaddress.IPv4Network("127.0.0.0/8"),
        ipaddress.IPv4Network("169.254.0.0/16"),
        ipaddress.IPv4Network("172.16.0.0/12"),
        ipaddress.IPv4Network("192.168.0.0/16"),
        ipaddress.IPv4Network("224.0.0.0/3"),
    )
    for ex in excludes:
        nxt: list[ipaddress.IPv4Network] = []
        for net in nets:
            if net.overlaps(ex):
                nxt.extend(net.address_exclude(ex))
            else:
                nxt.append(net)
        nets = sorted(nxt)
    return tuple(str(n) for n in nets)


# Public IPv4 blocks excluding 0/8, 10/8, 127/8, 169.254/16, 172.16/12, 192.168/16, multicast/reserved.
ROUTED_IP_BLOCKS: tuple[str, ...] = _compute_routed_ip_blocks()

_IPV4_RE = re.compile(r"^(\d{1,3}\.){3}\d{1,3}(/\d{1,2})?$")
_IPV6_RE = re.compile(r"^[0-9A-Fa-f:.]+(/\d{1,3})?$")


def protocol_name(ptype: ProfileType) -> str:
    mapping = {
        ProfileType.VMESS: "vmess",
        ProfileType.VLESS: "vless",
        ProfileType.TROJAN: "trojan",
        ProfileType.SHADOWSOCKS: "shadowsocks",
        ProfileType.SOCKS: "socks",
        ProfileType.HTTP: "http",
        ProfileType.WIREGUARD: "wireguard",
        ProfileType.HYSTERIA2: "hysteria",
    }
    if ptype == ProfileType.NAIVE:
        raise ValueError("NaiveProxy is not supported by Xray-core")
    if ptype == ProfileType.BALANCER:
        raise ValueError("Balancer is not a concrete outbound")
    return mapping[ptype]


def build_outbound(profile: Profile, tag: str = PROXY_TAG, fwmark: int = 0) -> dict:
    """Build one Xray outbound dictionary in flat Xray-core settings dialect."""
    ob: dict = {
        "tag": tag,
        "protocol": protocol_name(profile.type),
        "settings": _outbound_settings(profile),
    }
    if profile.type != ProfileType.WIREGUARD:
        stream = _stream_settings(profile)
        if fwmark > 0:
            if stream is None:
                stream = {"network": "tcp"}
            sockopt = dict(stream.get("sockopt") or {})
            sockopt["mark"] = fwmark
            stream["sockopt"] = sockopt
        if stream is not None:
            ob["streamSettings"] = stream
    ob["mux"] = {"enabled": False}
    return ob


def _host(profile: Profile) -> str:
    return ipv6_brackets(profile.server)


def _outbound_settings(p: Profile) -> dict:
    if p.type == ProfileType.VMESS:
        return {
            "address": _host(p),
            "port": p.server_port,
            "id": p.password,
            "security": p.method or "auto",
            "level": USER_LEVEL,
        }
    if p.type == ProfileType.VLESS:
        out: dict = {
            "address": _host(p),
            "port": p.server_port,
            "id": p.password,
            "encryption": p.method or "none",
            "level": USER_LEVEL,
        }
        if p.flow:
            out["flow"] = p.flow
        return out
    if p.type == ProfileType.TROJAN:
        out = {
            "address": _host(p),
            "port": p.server_port,
            "password": p.password,
            "level": USER_LEVEL,
        }
        if p.flow:
            out["flow"] = p.flow
        return out
    if p.type == ProfileType.SHADOWSOCKS:
        return {
            "address": _host(p),
            "port": p.server_port,
            "method": p.method,
            "password": p.password,
            "level": USER_LEVEL,
        }
    if p.type in (ProfileType.SOCKS, ProfileType.HTTP):
        out = {"address": _host(p), "port": p.server_port, "level": USER_LEVEL}
        if p.username:
            out["user"] = p.username
        if p.password:
            out["pass"] = p.password
        return out
    if p.type == ProfileType.HYSTERIA2:
        return {"version": 2, "address": _host(p), "port": p.server_port}
    if p.type == ProfileType.WIREGUARD:
        peer: dict = {
            "publicKey": p.public_key,
            "endpoint": f"{_host(p)}:{p.server_port}",
            "keepAlive": 0,
        }
        if p.wg_preshared_key:
            peer["preSharedKey"] = p.wg_preshared_key
        wg: dict = {
            "secretKey": p.wg_secret_key,
            "address": [a.strip() for a in p.wg_local_address.split(",") if a.strip()],
            "peers": [peer],
            "mtu": p.wg_mtu if p.wg_mtu > 0 else 1420,
            "remoteDNS": ["1.1.1.1", "8.8.8.8"],
        }
        res_bytes = [
            int(part.strip())
            for part in p.wg_reserved.split(",")
            if part.strip().isdigit()
        ]
        if len(res_bytes) == 3:
            wg["reserved"] = res_bytes
        return wg
    raise ValueError(f"Unsupported profile type: {p.type}")


def _stream_settings(p: Profile) -> dict | None:
    raw_net = p.network or "tcp"
    if p.type == ProfileType.HYSTERIA2 or raw_net == "hysteria":
        network = "hysteria"
    elif raw_net in ("http", "h2", "splithttp"):
        network = "xhttp"
    else:
        network = raw_net
    stream: dict = {"network": network}

    if p.security == "tls":
        stream["security"] = "tls"
        stream["tlsSettings"] = _tls_settings(p)
    elif p.security == "reality":
        stream["security"] = "reality"
        stream["realitySettings"] = _reality_settings(p)

    t_pair = _transport_settings(p)
    if t_pair is not None:
        stream[t_pair[0]] = t_pair[1]

    if p.type == ProfileType.HYSTERIA2 or p.network == "hysteria":
        stream["hysteriaSettings"] = {"version": 2, "auth": p.password}
        fm = _final_mask(p)
        if fm is not None:
            stream["finalmask"] = fm

    if len(stream) > 1 or network not in ("tcp", "raw"):
        return stream
    return None


def _tls_settings(p: Profile) -> dict:
    tls: dict = {}
    if p.sni:
        tls["serverName"] = p.sni
    if p.allow_insecure:
        tls["allowInsecure"] = True
    if p.tls_trust_certificate:
        tls["disableSystemRoot"] = True
        tls["certificates"] = [
            {"usage": "verify", "certificate": p.tls_trust_certificate.splitlines()}
        ]
    if p.fingerprint:
        tls["fingerprint"] = p.fingerprint
    alpn = [a.strip() for a in p.alpn.split(",") if a.strip()]
    if not alpn and (p.type == ProfileType.HYSTERIA2 or p.network == "hysteria"):
        alpn = ["h3"]
    if alpn:
        tls["alpn"] = alpn
    return tls


def _reality_settings(p: Profile) -> dict:
    rel: dict = {"publicKey": p.public_key, "show": False}
    if p.sni:
        rel["serverName"] = p.sni
    if p.fingerprint:
        rel["fingerprint"] = p.fingerprint
    if p.short_id:
        rel["shortId"] = p.short_id
    if p.spider_x:
        rel["spiderX"] = p.spider_x
    return rel


def _transport_settings(p: Profile) -> tuple[str, dict] | None:
    net = p.network
    if net in ("tcp", "raw"):
        if p.header_type != "http":
            return None
        req: dict = {"path": [p.path or "/"]}
        hosts = [h.strip() for h in p.host.split(",") if h.strip()]
        if hosts:
            req["headers"] = {"Host": hosts}
        return "tcpSettings", {"header": {"type": "http", "request": req}}
    if net in ("kcp", "mkcp"):
        kcp: dict = {"header": {"type": p.header_type or "none"}}
        if p.seed:
            kcp["seed"] = p.seed
        return "kcpSettings", kcp
    if net in ("ws", "websocket"):
        ws: dict = {"path": p.path}
        if p.host:
            ws["host"] = p.host
        return "wsSettings", ws
    if net == "httpupgrade":
        up: dict = {"path": p.path}
        if p.host:
            up["host"] = p.host
        return "httpupgradeSettings", up
    if net == "grpc":
        grpc: dict = {"serviceName": p.service_name}
        if p.authority:
            grpc["authority"] = p.authority
        if p.mode == "multi":
            grpc["multiMode"] = True
        return "grpcSettings", grpc
    if net in ("xhttp", "splithttp", "http", "h2"):
        is_legacy_h2 = net in ("http", "h2")
        xh: dict = {
            "path": p.path or ("/" if is_legacy_h2 else ""),
            "mode": "stream-one" if is_legacy_h2 else (p.mode or "auto"),
        }
        if p.host:
            xh["host"] = p.host
        if p.xhttp_extra:
            try:
                xh["extra"] = json.loads(p.xhttp_extra)
            except Exception:
                pass
        return "xhttpSettings", xh
    return None


def _final_mask(p: Profile) -> dict | None:
    udp: list[dict] = []
    if p.obfs_password:
        udp.append({"type": "salamander", "settings": {"password": p.obfs_password}})
    if p.port_hopping:
        udp.append(
            {
                "type": "udphop",
                "settings": {
                    "mode": "intervalremote",
                    "interval": p.port_hopping_interval or "30",
                    "remotePorts": p.port_hopping,
                },
            }
        )
    if not udp and p.hysteria_up_mbps is None and p.hysteria_down_mbps is None:
        return None
    fm: dict = {}
    if udp:
        fm["udp"] = udp
    if p.hysteria_up_mbps is not None or p.hysteria_down_mbps is not None:
        qp: dict = {"congestion": "brutal"}
        if p.hysteria_up_mbps is not None:
            qp["brutalUp"] = f"{p.hysteria_up_mbps} mbps"
        if p.hysteria_down_mbps is not None:
            qp["brutalDown"] = f"{p.hysteria_down_mbps} mbps"
        fm["quicParams"] = qp
    return fm


def _sniffing_block() -> dict:
    return {"enabled": True, "destOverride": ["http", "tls", "quic"]}


def _member_tag(index: int) -> str:
    return PROXY_TAG if index == 0 else f"{PROXY_TAG}-{index + 1}"


def _is_ip_entry(entry: str) -> bool:
    if _IPV4_RE.fullmatch(entry):
        try:
            ipaddress.ip_network(entry, strict=False)
            return True
        except ValueError:
            return False
    if ":" in entry and _IPV6_RE.fullmatch(entry):
        try:
            ipaddress.ip_network(entry, strict=False)
            return True
        except ValueError:
            return False
    return False


def _custom_route_rules(
    entries: tuple[str, ...], outbound: str | None, balancer: str | None = None
) -> list[dict]:
    domains: list[str] = []
    ips: list[str] = []
    for raw in entries:
        e = raw.strip()
        if not e:
            continue
        low = e.lower()
        if low.startswith("geoip:"):
            ips.append("geoip:" + e[6:])
        elif low.startswith("geosite:"):
            domains.append("geosite:" + e[8:])
        elif low.startswith("ext:"):
            file_part = e[4:].split(":", 1)[0].lower()
            (ips if "geoip" in file_part else domains).append(e)
        elif low.startswith(("domain:", "full:", "regexp:", "keyword:", "dotless:")):
            domains.append(e)
        elif _is_ip_entry(e):
            ips.append(e)
        else:
            domains.append(f"domain:{e}")

    rules: list[dict] = []
    for field_name, vals in (("domain", domains), ("ip", ips)):
        if vals:
            deduped = list(dict.fromkeys(vals))
            r: dict = {"type": "field", field_name: deduped}
            if balancer:
                r["balancerTag"] = balancer
            elif outbound:
                r["outboundTag"] = outbound
            rules.append(r)
    return rules


def _panel_rules(raw_rules: str, balanced: bool) -> list[dict]:
    if not raw_rules.strip():
        return []
    try:
        parsed = json.loads(raw_rules)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[dict] = []
    for r in parsed:
        if not isinstance(r, dict):
            continue
        target = str(r.get("outboundTag") or r.get("balancerTag") or "").strip().lower()
        rewritten = dict(r)
        rewritten.pop("outboundTag", None)
        rewritten.pop("balancerTag", None)
        if target in ("direct", "freedom", "bypass"):
            rewritten["outboundTag"] = DIRECT_TAG
        elif target in ("block", "blackhole"):
            rewritten["outboundTag"] = BLOCK_TAG
        elif balanced:
            rewritten["balancerTag"] = BALANCER_TAG
        else:
            rewritten["outboundTag"] = PROXY_TAG
        out.append(rewritten)
    return out


def _is_valid_remote_dns(addr: str) -> bool:
    """Return True if DNS address does not point to loopback, unspecified, link-local, or TUN peer."""
    val = addr.strip().strip("[]")
    if not val or val.lower() == "localhost":
        return False
    try:
        ip_obj = ipaddress.ip_address(val)
    except ValueError:
        return True
    if ip_obj.is_loopback or ip_obj.is_unspecified or ip_obj.is_link_local:
        return False
    if ip_obj.version == 4 and ip_obj in ipaddress.IPv4Network("172.18.0.0/15"):
        return False
    return True


def _build_tun_dns_block(
    profiles: list[Profile],
    dns_servers: tuple[str, ...] | list[str],
    dns_hosts: dict[str, list[str]] | None,
    direct_dns_servers: list[str] | None,
) -> dict:
    proxy_domains: list[str] = []
    seen_hosts: set[str] = set()
    for prof in profiles:
        host = (prof.server or "").strip().strip("[]")
        if host and not _is_ip_entry(host) and host not in seen_hosts:
            seen_hosts.add(host)
            proxy_domains.append(f"full:{host}")

    servers: list[dict | str] = []
    if proxy_domains:
        bootstrap = [s.strip() for s in (direct_dns_servers or []) if s and s.strip()]
        if not bootstrap:
            bootstrap = ["77.88.8.8", "1.1.1.1"]
        for idx, addr in enumerate(bootstrap[:2]):
            servers.append(
                {
                    "address": addr,
                    "tag": DNS_DIRECT_IN_TAG,
                    "domains": proxy_domains,
                    "skipFallback": idx == len(bootstrap[:2]) - 1,
                }
            )

    upstream = [s.strip() for s in dns_servers if s and _is_valid_remote_dns(s)]
    if not upstream:
        upstream = ["1.1.1.1", "8.8.8.8"]
    for addr in upstream:
        servers.append({"address": addr})

    return {
        "tag": DNS_PROXY_IN_TAG,
        "queryStrategy": "UseIPv4",
        "disableFallbackIfMatch": True,
        "hosts": dict(dns_hosts or {}),
        "servers": servers,
    }


def build_full_config(
    profile: Profile,
    settings: ConnectionSettings,
    members: list[Profile] | None = None,
    api_port: int = 0,
    socks_port: int | None = None,
    http_port: int | None = None,
    dns_hosts: dict[str, list[str]] | None = None,
    direct_dns_servers: list[str] | None = None,
    zapret_mark: int = 0,
    direct_no_zapret_mark: int = 0,
) -> str:
    """Build complete Xray JSON config for TUN, PROXY, or MIXED mode."""
    members = members or []
    if profile.type == ProfileType.BALANCER and not members:
        raise ValueError("Balancer has no usable servers")
    if profile.type == ProfileType.NAIVE:
        raise ValueError("NaiveProxy is not supported by Xray-core")

    balancer_members = members if profile.type == ProfileType.BALANCER else []
    strategy = profile.balancer_strategy or "random"
    effective_socks = socks_port if socks_port is not None else settings.local_socks_port
    effective_http = http_port if http_port is not None else settings.local_http_port
    needs_tun = settings.tunnel_mode in (TunnelMode.TUN, TunnelMode.MIXED)

    inbounds: list[dict] = []
    if api_port > 0:
        inbounds.append(
            {
                "tag": API_TAG,
                "listen": "127.0.0.1",
                "port": api_port,
                "protocol": "dokodemo-door",
                "settings": {"address": "127.0.0.1"},
            }
        )

    # Always expose local SOCKS5 on loopback (internal probes + proxy/mixed apps).
    inbounds.append(
        {
            "tag": SOCKS_TAG,
            "listen": "127.0.0.1",
            "port": effective_socks,
            "protocol": "socks",
            "settings": {"auth": "noauth", "udp": True, "userLevel": USER_LEVEL},
            "sniffing": _sniffing_block(),
        }
    )

    if settings.tunnel_mode in (TunnelMode.PROXY, TunnelMode.MIXED):
        inbounds.append(
            {
                "tag": HTTP_TAG,
                "listen": "127.0.0.1",
                "port": effective_http,
                "protocol": "http",
                "settings": {"userLevel": USER_LEVEL},
                "sniffing": _sniffing_block(),
            }
        )

    if needs_tun:
        route_cidrs = (
            list(ROUTED_IP_BLOCKS) + ["2000::/3"]
            if settings.bypass_lan
            else ["0.0.0.0/0", "::/0"]
        )
        inbounds.append(
            {
                "tag": TUN_TAG,
                "protocol": "tun",
                "settings": {
                    "name": settings.tun_name,
                    "mtu": settings.tun_mtu,
                    "userLevel": USER_LEVEL,
                    "gateway": ["172.19.0.1/30", "fd00:19::1/126"],
                    "autoSystemRoutingTable": route_cidrs,
                    "autoOutboundsInterface": "auto",
                },
                "sniffing": _sniffing_block(),
            }
        )

    outbounds: list[dict] = []
    if balancer_members:
        for idx, member in enumerate(balancer_members):
            outbounds.append(build_outbound(member, _member_tag(idx), fwmark=zapret_mark))
    else:
        outbounds.append(build_outbound(profile, PROXY_TAG, fwmark=zapret_mark))

    outbounds.append(
        {
            "tag": DIRECT_TAG,
            "protocol": "freedom",
            "settings": {},
            "streamSettings": {"sockopt": {"domainStrategy": "UseIPv4"}},
        }
    )
    use_marked_direct = bool(needs_tun and settings.direct_apps and direct_no_zapret_mark > 0)
    if use_marked_direct:
        outbounds.append(
            {
                "tag": DIRECT_NO_ZAPRET_TAG,
                "protocol": "freedom",
                "settings": {},
                "streamSettings": {
                    "sockopt": {
                        "domainStrategy": "UseIPv4",
                        "mark": direct_no_zapret_mark,
                    }
                },
            }
        )
    outbounds.append(
        {
            "tag": BLOCK_TAG,
            "protocol": "blackhole",
            "settings": {"response": {"type": "http"}},
        }
    )
    if needs_tun:
        outbounds.append({"tag": DNS_OUT_TAG, "protocol": "dns"})

    routing = _build_routing(
        mode=settings.routing_mode,
        balanced=bool(balancer_members),
        strategy=strategy,
        profile_rules=profile.routing_rules if settings.routing_mode == RoutingMode.GLOBAL else "",
        geodata_sources=profile.geodata_sources,
        custom=settings.custom_routing,
        has_api=api_port > 0,
        needs_tun=needs_tun,
        direct_apps=settings.direct_apps if needs_tun else (),
        zapret_apps=settings.zapret_apps if needs_tun else (),
        use_marked_direct=use_marked_direct,
    )

    dns_block = (
        _build_tun_dns_block(
            balancer_members or [profile],
            settings.dns_servers,
            dns_hosts,
            direct_dns_servers,
        )
        if needs_tun
        else {"hosts": dict(dns_hosts or {}), "servers": ["localhost", *settings.dns_servers]}
    )

    cfg: dict = {
        "stats": {},
        "log": {"access": "none", "loglevel": "warning"},
        "policy": {
            "levels": {
                str(USER_LEVEL): {
                    "handshake": 4,
                    "connIdle": 300,
                    "uplinkOnly": 1,
                    "downlinkOnly": 1,
                }
            },
            "system": {
                "statsOutboundUplink": True,
                "statsOutboundDownlink": True,
            },
        },
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": routing,
        "dns": dns_block,
    }
    if api_port > 0:
        cfg["api"] = {"tag": API_TAG, "services": ["StatsService"]}
    if balancer_members and strategy in OBSERVING_STRATEGIES:
        cfg["observatory"] = {
            "subjectSelector": [PROXY_TAG],
            "probeURL": settings.delay_test_url,
            "probeInterval": OBSERVATORY_PROBE_INTERVAL,
            "enableConcurrency": True,
        }
    return json.dumps(cfg)


def _build_routing(
    mode: RoutingMode,
    balanced: bool,
    strategy: str,
    profile_rules: str,
    geodata_sources: str,
    custom: CustomRouting,
    has_api: bool,
    needs_tun: bool = False,
    direct_apps: tuple[str, ...] = (),
    zapret_apps: tuple[str, ...] = (),
    use_marked_direct: bool = False,
) -> dict:
    routing: dict = {"domainStrategy": "AsIs"}
    if balanced:
        bal: dict = {
            "tag": BALANCER_TAG,
            "selector": [PROXY_TAG],
            "strategy": {"type": strategy},
        }
        if strategy.lower() in OBSERVING_STRATEGIES:
            bal["fallbackTag"] = PROXY_TAG
        routing["balancers"] = [bal]

    rules: list[dict] = []
    if has_api:
        rules.append({"type": "field", "inboundTag": [API_TAG], "outboundTag": API_TAG})
    if needs_tun:
        rules.append({"type": "field", "inboundTag": [TUN_TAG], "port": "53", "outboundTag": DNS_OUT_TAG})
        rules.append({"type": "field", "inboundTag": [DNS_DIRECT_IN_TAG], "outboundTag": DIRECT_TAG})
        proxy_dns_rule: dict = {"type": "field", "inboundTag": [DNS_PROXY_IN_TAG]}
        if balanced:
            proxy_dns_rule["balancerTag"] = BALANCER_TAG
        else:
            proxy_dns_rule["outboundTag"] = PROXY_TAG
        rules.append(proxy_dns_rule)

    def _append_process_rules() -> None:
        if direct_apps:
            rules.append(
                {
                    "type": "field",
                    "process": list(direct_apps),
                    "outboundTag": DIRECT_NO_ZAPRET_TAG if use_marked_direct else DIRECT_TAG,
                }
            )
        if zapret_apps:
            rules.append(
                {
                    "type": "field",
                    "process": list(zapret_apps),
                    "outboundTag": DIRECT_TAG,
                }
            )

    if custom.enabled:
        process_inserted = False
        for stage in custom.stage_order:
            entries = (
                custom.blocked
                if stage == CustomRouteStage.BLOCKED
                else custom.direct
                if stage == CustomRouteStage.DIRECT
                else custom.proxy
            )
            outbound = (
                BLOCK_TAG
                if stage == CustomRouteStage.BLOCKED
                else DIRECT_TAG
                if stage == CustomRouteStage.DIRECT
                else (None if balanced else PROXY_TAG)
            )
            balancer = BALANCER_TAG if (balanced and stage == CustomRouteStage.PROXY) else None
            rules.extend(_custom_route_rules(entries, outbound, balancer))
            if stage == CustomRouteStage.BLOCKED:
                _append_process_rules()
                process_inserted = True
        if not process_inserted:
            _append_process_rules()
        catch: dict = {"type": "field", "network": "tcp,udp"}
        if balanced:
            catch["balancerTag"] = BALANCER_TAG
        else:
            catch["outboundTag"] = PROXY_TAG
        rules.append(catch)
    else:
        _append_process_rules()
        effective = (
            RoutingMode.DISABLED
            if mode == RoutingMode.GLOBAL and not profile_rules.strip()
            else mode
        )
        if effective.region:
            reg = effective.region
            rules.append({"type": "field", "protocol": ["bittorrent"], "outboundTag": DIRECT_TAG})
            doms = []
            if reg == "ru":
                doms.append("geosite:category-ru")
            elif reg == "ir":
                doms.append("geosite:category-ir")
            elif reg == "cn":
                doms.append("geosite:cn")
            doms.append(f"domain:{reg}")
            rules.append({"type": "field", "domain": doms, "outboundTag": DIRECT_TAG})
            rules.append({"type": "field", "ip": [f"geoip:{reg}"], "outboundTag": DIRECT_TAG})

        if effective != RoutingMode.DISABLED:
            rules.append({"type": "field", "port": "443", "network": "udp", "outboundTag": BLOCK_TAG})
            rules.append({"type": "field", "ip": ["geoip:private"], "outboundTag": DIRECT_TAG})
            rules.append({"type": "field", "domain": ["geosite:private"], "outboundTag": DIRECT_TAG})
            for pr in _panel_rules(profile_rules, balanced):
                rules.append(rewrite_rule(pr, geodata_sources))

        if balanced:
            rules.append({"type": "field", "network": "tcp,udp", "balancerTag": BALANCER_TAG})

    routing["rules"] = rules
    return routing


def build_test_config(profile: Profile, socks_port: int) -> str:
    """Single-outbound test config exposing one local SOCKS5 port for latency probing."""
    if profile.type == ProfileType.NAIVE:
        raise ValueError("NaiveProxy is not supported by Xray-core")
    return json.dumps(
        {
            "log": {"loglevel": "warning"},
            "inbounds": [
                {
                    "tag": "probe",
                    "listen": "127.0.0.1",
                    "port": socks_port,
                    "protocol": "socks",
                    "settings": {"auth": "noauth", "udp": False},
                }
            ],
            "outbounds": [build_outbound(profile, PROXY_TAG)],
            "routing": {"domainStrategy": "AsIs", "rules": []},
        }
    )


def build_batch_probe_config(targets: list[tuple[Profile, int]]) -> str:
    """Multi-outbound ephemeral Xray config mapping each local SOCKS port -> outbound tag."""
    inbounds: list[dict] = []
    outbounds: list[dict] = []
    rules: list[dict] = []
    for idx, (prof, port) in enumerate(targets):
        in_tag = f"in-{idx}"
        out_tag = f"out-{idx}"
        inbounds.append(
            {
                "tag": in_tag,
                "listen": "127.0.0.1",
                "port": port,
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": False},
            }
        )
        outbounds.append(build_outbound(prof, out_tag))
        rules.append({"type": "field", "inboundTag": [in_tag], "outboundTag": out_tag})
    return json.dumps(
        {
            "log": {"loglevel": "none"},
            "inbounds": inbounds,
            "outbounds": outbounds,
            "routing": {"domainStrategy": "AsIs", "rules": rules},
        }
    )
