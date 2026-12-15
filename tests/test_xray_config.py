"""Tests for XrayConfigBuilder (TUN, PROXY, MIXED modes, balancers, custom routing)."""

import json
from pathlib import Path

from chumpy_linux.core.models import (
    ConnectionSettings,
    CustomRouteStage,
    CustomRouting,
    Profile,
    ProfileType,
    RoutingMode,
    TunnelMode,
)
from chumpy_linux.core.xray_config import build_full_config, build_outbound, build_test_config


def _sample_vless() -> Profile:
    return Profile(
        id="p1",
        type=ProfileType.VLESS,
        remarks="FI",
        server="198.51.100.10",
        server_port=443,
        password="11111111-1111-1111-1111-111111111111",
        method="none",
        network="xhttp",
        path="/xh",
        security="reality",
        sni="cdn.example.com",
        fingerprint="chrome",
        public_key="PUBKEY",
        short_id="ab",
    ).with_link_key()


def test_build_full_config_modes():
    p = _sample_vless()

    proxy_cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(tunnel_mode=TunnelMode.PROXY, local_socks_port=10808, local_http_port=10809),
            api_port=18080,
        )
    )
    protocols = {ib["protocol"] for ib in proxy_cfg["inbounds"]}
    assert protocols == {"dokodemo-door", "socks", "http"}

    tun_cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(tunnel_mode=TunnelMode.TUN, bypass_lan=True),
            api_port=18080,
        )
    )
    tun_in = next(ib for ib in tun_cfg["inbounds"] if ib["protocol"] == "tun")
    assert "0.0.0.0/0" not in tun_in["settings"]["autoSystemRoutingTable"]
    assert "1.0.0.0" not in tun_in["settings"]["autoSystemRoutingTable"]
    assert "8.0.0.0/7" in tun_in["settings"]["autoSystemRoutingTable"]
    assert tun_in["settings"]["autoOutboundsInterface"] == "auto"

    mixed_cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(tunnel_mode=TunnelMode.MIXED, bypass_lan=False),
            api_port=18080,
        )
    )
    mixed_protocols = {ib["protocol"] for ib in mixed_cfg["inbounds"]}
    assert mixed_protocols == {"dokodemo-door", "socks", "http", "tun"}
    mixed_tun = next(ib for ib in mixed_cfg["inbounds"] if ib["protocol"] == "tun")
    assert mixed_tun["settings"]["autoSystemRoutingTable"] == ["0.0.0.0/0", "::/0"]


def test_custom_routing_and_region_bypass():
    p = _sample_vless()
    custom = CustomRouting(
        enabled=True,
        blocked=("geosite:category-ads-all", "1.1.1.1"),
        direct=("example.ru", "192.168.0.0/16"),
        proxy=("geosite:youtube",),
        stage_order=(CustomRouteStage.DIRECT, CustomRouteStage.BLOCKED, CustomRouteStage.PROXY),
    )
    cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(tunnel_mode=TunnelMode.PROXY, routing_mode=RoutingMode.BYPASS_RU, custom_routing=custom),
            api_port=18080,
        )
    )
    rules = cfg["routing"]["rules"]
    # First rule is API inbound rule, then custom routing rules in stage_order.
    assert rules[1]["outboundTag"] == "direct"
    assert rules[1]["domain"] == ["domain:example.ru"]
    assert rules[2]["ip"] == ["192.168.0.0/16"]
    assert rules[3]["outboundTag"] == "block"
    assert rules[-1]["network"] == "tcp,udp"
    assert rules[-1]["outboundTag"] == "proxy"


def test_balancer_and_hysteria2_outbound():
    hy = Profile(
        id="hy1",
        type=ProfileType.HYSTERIA2,
        server="hy.example.com",
        server_port=8443,
        password="auth",
        network="hysteria",
        security="tls",
        sni="hy.example.com",
        obfs_password="obfs",
        port_hopping="20000-30000",
        port_hopping_interval="30",
        hysteria_up_mbps=50,
        hysteria_down_mbps=200,
    ).with_link_key()
    ob = build_outbound(hy)
    assert ob["protocol"] == "hysteria"
    assert ob["streamSettings"]["finalmask"]["quicParams"]["brutalUp"] == "50 mbps"

    p1 = _sample_vless()
    bal = Profile(
        id="b1",
        type=ProfileType.BALANCER,
        remarks="Auto",
        balancer_strategy="leastping",
        balancer_members=f"{p1.link_key}\n{hy.link_key}",
    ).with_link_key()
    cfg = json.loads(
        build_full_config(
            bal,
            ConnectionSettings(tunnel_mode=TunnelMode.PROXY),
            members=[p1, hy],
            api_port=18080,
        )
    )
    assert "observatory" in cfg
    assert cfg["routing"]["balancers"][0]["strategy"]["type"] == "leastping"

    test_cfg = json.loads(build_test_config(p1, socks_port=19001))
    assert test_cfg["inbounds"][0]["port"] == 19001


def test_h2_http_transport_maps_to_xhttp_stream_one_and_passes_xray(tmp_path):
    xray_bin = Path(__file__).resolve().parent.parent / "bin" / "xray"
    assets_geo = Path(__file__).resolve().parent.parent / "assets" / "geo"
    for net in ("http", "h2"):
        p = Profile(
            id=f"p-{net}",
            type=ProfileType.VLESS,
            remarks="H2Node",
            server="198.51.100.20",
            server_port=443,
            password="11111111-1111-1111-1111-111111111111",
            method="none",
            network=net,
            path="/h2path",
            host="cdn.test",
            security="tls",
            sni="cdn.test",
        ).with_link_key()
        cfg = json.loads(build_full_config(p, ConnectionSettings(tunnel_mode=TunnelMode.PROXY), api_port=18080))
        proxy_ob = cfg["outbounds"][0]
        assert proxy_ob["streamSettings"]["network"] == "xhttp"
        assert proxy_ob["streamSettings"]["xhttpSettings"]["mode"] == "stream-one"
        assert proxy_ob["streamSettings"]["xhttpSettings"]["path"] == "/h2path"

        direct_ob = next(o for o in cfg["outbounds"] if o["tag"] == "direct")
        assert "domainStrategy" not in direct_ob.get("settings", {})
        assert direct_ob["streamSettings"]["sockopt"]["domainStrategy"] == "UseIPv4"

        if xray_bin.is_file():
            import subprocess

            cfg_file = tmp_path / f"{net}.json"
            cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
            res = subprocess.run(
                [str(xray_bin), "run", "-test", "-c", str(cfg_file)],
                env={"XRAY_LOCATION_ASSET": str(assets_geo)},
                capture_output=True,
                text=True,
            )
            assert res.returncode == 0, res.stderr
            assert "freedom.domainStrategy" not in (res.stdout + res.stderr)


def test_tun_config_prevents_dns_loop_and_excludes_loopback(tmp_path):
    import ipaddress

    xray_bin = Path(__file__).resolve().parent.parent / "bin" / "xray"
    assets_geo = Path(__file__).resolve().parent.parent / "assets" / "geo"
    p = Profile(
        id="p-dom",
        type=ProfileType.VLESS,
        remarks="DomainServer",
        server="edge.example.com",
        server_port=443,
        password="11111111-1111-1111-1111-111111111111",
        method="none",
        network="tcp",
        security="tls",
        sni="edge.example.com",
    ).with_link_key()

    cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(
                tunnel_mode=TunnelMode.TUN,
                routing_mode=RoutingMode.DISABLED,
                bypass_lan=True,
                dns_servers=("1.1.1.1", "8.8.8.8"),
            ),
            api_port=18080,
            direct_dns_servers=["77.88.8.8"],
        )
    )

    tun_in = next(ib for ib in cfg["inbounds"] if ib["protocol"] == "tun")
    nets = [ipaddress.ip_network(c) for c in tun_in["settings"]["autoSystemRoutingTable"]]
    assert not any(ipaddress.ip_address("127.0.0.53") in n for n in nets)
    assert not any(ipaddress.ip_address("169.254.1.1") in n for n in nets)

    # TUN DNS must not loop through "localhost" and must handle port 53 via dns outbound.
    dns_servers = cfg["dns"]["servers"]
    assert "localhost" not in dns_servers
    assert any(ob.get("protocol") == "dns" and ob.get("tag") == "dns-out" for ob in cfg["outbounds"])
    rules = cfg["routing"]["rules"]
    assert any(
        r.get("inboundTag") == ["tun"] and r.get("port") == "53" and r.get("outboundTag") == "dns-out"
        for r in rules
    )
    assert any(
        isinstance(s, dict) and "full:edge.example.com" in (s.get("domains") or []) and s.get("tag") == "dns-direct-in"
        for s in dns_servers
    )
    assert any(r.get("inboundTag") == ["dns-direct-in"] and r.get("outboundTag") == "direct" for r in rules)
    assert any(r.get("inboundTag") == ["dns-proxy-in"] and r.get("outboundTag") == "proxy" for r in rules)

    if xray_bin.is_file():
        import subprocess

        cfg_file = tmp_path / "tun-dns.json"
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
        res = subprocess.run(
            [str(xray_bin), "run", "-test", "-c", str(cfg_file)],
            env={"XRAY_LOCATION_ASSET": str(assets_geo)},
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr


def test_tun_filters_loopback_dns_and_bracketed_ipv6():
    p = Profile(
        id="p-v6",
        type=ProfileType.VLESS,
        remarks="IPv6Host",
        server="[2001:db8::1]",
        server_port=443,
        password="11111111-1111-1111-1111-111111111111",
        method="none",
        network="tcp",
        security="tls",
    ).with_link_key()

    cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(
                tunnel_mode=TunnelMode.TUN,
                routing_mode=RoutingMode.DISABLED,
                dns_servers=("127.0.0.53", "172.19.0.2", "::1", "localhost"),
            ),
            api_port=18080,
            direct_dns_servers=["77.88.8.8"],
        )
    )
    addrs = [s["address"] if isinstance(s, dict) else s for s in cfg["dns"]["servers"]]
    assert addrs == ["1.1.1.1", "8.8.8.8"]
    assert not any(
        isinstance(s, dict) and s.get("domains") for s in cfg["dns"]["servers"]
    )


def test_zapret_mark_and_split_apps_config(tmp_path):
    from chumpy_linux.core.xray_config import DIRECT_NO_ZAPRET_TAG, ZAPRET_FWMARK

    xray_bin = Path(__file__).resolve().parent.parent / "bin" / "xray"
    assets_geo = Path(__file__).resolve().parent.parent / "assets" / "geo"
    p = Profile(
        id="p-zap",
        type=ProfileType.VLESS,
        remarks="ZapretTest",
        server="198.51.100.1",
        server_port=443,
        password="11111111-1111-1111-1111-111111111111",
        method="none",
        network="tcp",
        security="tls",
    ).with_link_key()

    cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(
                tunnel_mode=TunnelMode.TUN,
                routing_mode=RoutingMode.DISABLED,
                zapret_compat=True,
                direct_apps=("qbittorrent", "steam"),
                zapret_apps=("discord", "Discord"),
            ),
            api_port=18080,
            zapret_mark=ZAPRET_FWMARK,
            direct_no_zapret_mark=ZAPRET_FWMARK,
        )
    )
    proxy_ob = next(ob for ob in cfg["outbounds"] if ob["tag"] == "proxy")
    direct_ob = next(ob for ob in cfg["outbounds"] if ob["tag"] == "direct")
    direct_nz_ob = next(ob for ob in cfg["outbounds"] if ob["tag"] == DIRECT_NO_ZAPRET_TAG)
    assert proxy_ob["streamSettings"]["sockopt"]["mark"] == 0x40000000
    assert "mark" not in direct_ob["streamSettings"]["sockopt"]
    assert direct_nz_ob["streamSettings"]["sockopt"]["mark"] == 0x40000000

    rules = cfg["routing"]["rules"]
    assert any(r.get("process") == ["qbittorrent", "steam"] and r.get("outboundTag") == DIRECT_NO_ZAPRET_TAG for r in rules)
    assert any(r.get("process") == ["discord", "Discord"] and r.get("outboundTag") == "direct" for r in rules)

    if xray_bin.is_file():
        import subprocess

        cfg_file = tmp_path / "zapret-split.json"
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
        res = subprocess.run(
            [str(xray_bin), "run", "-test", "-c", str(cfg_file)],
            env={"XRAY_LOCATION_ASSET": str(assets_geo)},
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr


def test_daemon_zapret_nft_bypass_and_cleanup(monkeypatch):
    from chumpy_linux.core.daemon import TunSessionRunner

    calls: list[tuple[list[str], str | None]] = []

    class _Res:
        returncode = 0
        stderr = ""

    def fake_which(name: str):
        return "/usr/bin/nft" if name == "nft" else None

    def fake_run(cmd, input=None, **kwargs):
        calls.append((list(cmd), input))
        return _Res()

    monkeypatch.setattr("chumpy_linux.core.daemon.shutil.which", fake_which)
    monkeypatch.setattr("chumpy_linux.core.daemon.subprocess.run", fake_run)

    runner = TunSessionRunner()
    runner._apply_zapret_bypass("chumpy0", queue_active=True)
    assert runner._zapret_nft_applied is True
    assert any(
        cmd == ["/usr/bin/nft", "-f", "-"]
        and "chumpy_zapret" in (inp or "")
        and "queue num 221 bypass" in (inp or "")
        for cmd, inp in calls
    )

    runner._clear_zapret_bypass()
    assert runner._zapret_nft_applied is False
    assert any(cmd == ["/usr/bin/nft", "delete", "table", "inet", "chumpy_zapret"] for cmd, _ in calls)

    # Also verify iptables fallback when nft fails.
    calls.clear()

    def fake_which_both(name: str):
        return f"/usr/bin/{name}" if name in ("nft", "iptables") else None

    def fake_run_nft_fails(cmd, input=None, **kwargs):
        calls.append((list(cmd), input))
        r = _Res()
        r.returncode = 1 if cmd[0].endswith("nft") else 0
        return r

    monkeypatch.setattr("chumpy_linux.core.daemon.shutil.which", fake_which_both)
    monkeypatch.setattr("chumpy_linux.core.daemon.subprocess.run", fake_run_nft_fails)
    runner._apply_zapret_bypass("chumpy0", queue_active=True)
    assert runner._zapret_nft_applied is False
    assert any(cmd == "/usr/bin/iptables" for cmd, _, _ in runner._zapret_ipt_rules)
    runner._clear_zapret_bypass()
    assert not runner._zapret_ipt_rules


def test_builtin_zapret_strategies_dry_run():
    import subprocess
    from chumpy_linux.core.zapret_engine import (
        ZAPRET_STRATEGIES,
        build_nfqws_args,
        bundled_zapret_assets_dir,
        resolve_nfqws_binary,
    )

    assets = bundled_zapret_assets_dir()
    assert (assets / "list-general.txt").is_file()
    for strat in ZAPRET_STRATEGIES:
        args = build_nfqws_args(assets, strat)
        assert "--qnum=221" in args
        assert "--dpi-desync-fwmark=0x40000000" in args

    try:
        nfqws_bin = resolve_nfqws_binary()
    except FileNotFoundError:
        return
    for strat in ZAPRET_STRATEGIES:
        res = subprocess.run(
            [str(nfqws_bin), "--dry-run", *build_nfqws_args(assets, strat)],
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        assert res.returncode == 0, f"{strat}: {res.stdout}\n{res.stderr}"


def test_custom_block_precedes_split_apps():
    from chumpy_linux.core.models import CustomRouting

    p = Profile(
        id="p-cb",
        type=ProfileType.VLESS,
        remarks="SplitBlock",
        server="198.51.100.1",
        server_port=443,
        password="11111111-1111-1111-1111-111111111111",
        method="none",
        network="tcp",
        security="tls",
    ).with_link_key()

    cfg = json.loads(
        build_full_config(
            p,
            ConnectionSettings(
                tunnel_mode=TunnelMode.TUN,
                direct_apps=("qbittorrent",),
                zapret_apps=("discord",),
                custom_routing=CustomRouting(enabled=True, blocked=("domain:ads.example",)),
            ),
            api_port=18080,
        )
    )
    rules = cfg["routing"]["rules"]
    block_idx = next(i for i, r in enumerate(rules) if r.get("outboundTag") == "block")
    app_idx = next(i for i, r in enumerate(rules) if r.get("process") == ["qbittorrent"])
    assert block_idx < app_idx


def test_daemon_zapret_stages_runtime_assets_and_policy_routing(monkeypatch):
    import stat
    import subprocess
    from chumpy_linux.core.daemon import TunSessionRunner
    from chumpy_linux.core.zapret_engine import build_nfqws_args, bundled_zapret_assets_dir, resolve_nfqws_binary

    runner = TunSessionRunner()
    staged = runner._prepare_runtime_zapret_assets(bundled_zapret_assets_dir())
    try:
        assert staged.is_dir()
        assert stat.S_IMODE(staged.stat().st_mode) == 0o755
        list_google = staged / "list-google.txt"
        assert list_google.is_file()
        assert stat.S_IMODE(list_google.stat().st_mode) == 0o644
        try:
            nfqws_bin = resolve_nfqws_binary()
        except FileNotFoundError:
            nfqws_bin = None
        if nfqws_bin is not None:
            dry = subprocess.run(
                [str(nfqws_bin), "--dry-run", *build_nfqws_args(staged, "general_alt9")],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            assert dry.returncode == 0, dry.stdout + dry.stderr
    finally:
        runner._cleanup_runtime_zapret_assets()
    assert not staged.exists()

    ip_calls: list[list[str]] = []

    class _IpRes:
        def __init__(self, rc: int = 0, stdout: str = ""):
            self.returncode = rc
            self.stdout = stdout
            self.stderr = ""

    def fake_ip_run(cmd, **kwargs):
        ip_calls.append(list(cmd))
        if cmd[1:5] == ["-4", "route", "show", "table"]:
            return _IpRes(
                0,
                "default via 192.168.1.1 dev wlan0 proto dhcp src 192.168.1.107 metric 600 linkdown\n"
                "1.0.0.0/8 dev chumpy0 metric 1\n"
                "192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.107 metric 600\n",
            )
        if cmd[1:5] == ["-6", "route", "show", "table"]:
            return _IpRes(0, "fe80::/64 dev wlan0 proto kernel metric 1024 pref medium\n")
        if cmd[2:4] == ["rule", "del"]:
            return _IpRes(2, "")
        return _IpRes(0, "")

    monkeypatch.setattr("chumpy_linux.core.daemon.shutil.which", lambda name: "/usr/bin/ip" if name == "ip" else None)
    monkeypatch.setattr("chumpy_linux.core.daemon.subprocess.run", fake_ip_run)

    runner._install_zapret_policy_routing("chumpy0")
    replaces = [c for c in ip_calls if len(c) > 3 and c[2:4] == ["route", "replace"]]
    assert len(replaces) == 3
    assert all("chumpy0" not in c and "linkdown" not in c for c in replaces)
    assert any(c[-2:] == ["table", "221"] and "wlan0" in c for c in replaces)
    assert any(c[:6] == ["/usr/bin/ip", "-4", "rule", "add", "fwmark", "0x40000000/0x40000000"] for c in ip_calls)

    ip_calls.clear()
    runner._clear_zapret_policy_routing()
    assert any(c[:5] == ["/usr/bin/ip", "-4", "rule", "del", "fwmark"] for c in ip_calls)
    assert any(c == ["/usr/bin/ip", "-4", "route", "flush", "table", "221"] for c in ip_calls)
    assert not runner._zapret_ip_rules




