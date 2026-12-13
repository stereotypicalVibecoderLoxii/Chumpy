"""Tests for subscription body decoding, headers, Clash YAML, Sing-box JSON, and Xray JSON."""

import base64
import json

from chumpy_linux.core.models import ProfileType, SpoofMode, UiSettings
from chumpy_linux.core.spoof import build_spoof_headers, happ_fingerprint
from chumpy_linux.core.subscription_headers import parse_response_metadata, web_url
from chumpy_linux.core.subscription_parser import is_nested_subscription_url, parse_subscription_body


def test_parse_headers_and_body_comments():
    body = """#profile-title: base64:0J/RgNC40LLQtdGC
#subscription-userinfo: upload=100; download=200; total=1000; expire=1893456000
#announce: Тест анонс
#support-url: https://t.me/support_test
vless://11111111-1111-1111-1111-111111111111@vpn.example.com:443?security=tls#US
"""
    headers = {
        "Profile-Title": ["Header Title"],
        "profile-update-interval": ["12"],
        "profile-logo": ["https://cdn.example.com/logo.png"],
        "routing": [
            "happ://routing/onadd/"
            + base64.b64encode(
                json.dumps({"Geoipurl": "https://cdn.example.com/geoip.dat"}).encode()
            ).decode()
        ],
    }
    meta = parse_response_metadata(headers, body)
    assert meta.title == "Header Title"
    assert meta.upload_bytes == 100
    assert meta.download_bytes == 200
    assert meta.total_bytes == 1000
    assert meta.expire_epoch_seconds == 1893456000
    assert meta.update_interval_hours == 12
    assert meta.logo_url == "https://cdn.example.com/logo.png"
    assert meta.support_url == "https://t.me/support_test"
    assert meta.announcement == "Тест анонс"
    assert json.loads(meta.geodata_sources)["geoip.dat"] == "https://cdn.example.com/geoip.dat"

    profiles = parse_subscription_body(body)
    assert len(profiles) == 1
    assert profiles[0].remarks == "US"


def test_parse_base64_body_and_nested_url():
    raw = "\n".join(
        [
            "#profile-title: B64Sub",
            "vless://11111111-1111-1111-1111-111111111111@a.example.com:443#NodeA",
            "trojan://pw@b.example.com:443#NodeB",
        ]
    )
    b64 = base64.b64encode(raw.encode()).decode()
    profiles = parse_subscription_body(b64)
    assert [p.remarks for p in profiles] == ["NodeA", "NodeB"]
    assert is_nested_subscription_url("https://sub.example.com/nested?fmt=xray") == (
        "https://sub.example.com/nested?fmt=xray"
    )
    assert is_nested_subscription_url("vless://uuid@a.com:443#A") is None


def test_parse_clash_yaml_with_rules():
    yaml_text = """
mode: rule
proxies:
  - name: "🇫🇮 FI"
    type: vless
    server: fi.example.com
    port: 443
    uuid: 11111111-1111-1111-1111-111111111111
    tls: true
    network: ws
    ws-opts:
      path: /ws
      headers:
        Host: fi.example.com
    client-fingerprint: chrome
rules:
  - DOMAIN-SUFFIX,ru,DIRECT
  - GEOSITE,category-ads-all,REJECT
  - MATCH,PROXY
"""
    profiles = parse_subscription_body(yaml_text)
    assert len(profiles) == 1
    p = profiles[0]
    assert p.type == ProfileType.VLESS
    assert p.network == "ws"
    assert p.host == "fi.example.com"
    assert p.path == "/ws"
    rules = json.loads(p.routing_rules)
    assert len(rules) == 3
    assert rules[0]["outboundTag"] == "direct"
    assert rules[1]["outboundTag"] == "block"


def test_parse_xray_json_with_balancer_and_singbox_outbounds():
    xray_doc = {
        "remarks": "Agg",
        "outbounds": [
            {
                "tag": "proxy-1",
                "protocol": "vless",
                "settings": {"address": "1.1.1.1", "port": 443, "id": "11111111-1111-1111-1111-111111111111", "encryption": "none"},
                "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {"publicKey": "PK1", "serverName": "sni.test"}},
            },
            {
                "tag": "proxy-2",
                "protocol": "vless",
                "settings": {"address": "2.2.2.2", "port": 443, "id": "11111111-1111-1111-1111-111111111111", "encryption": "none"},
                "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {"publicKey": "PK2", "serverName": "sni.test"}},
            },
        ],
        "routing": {
            "balancers": [{"tag": "auto", "selector": ["proxy-"], "strategy": {"type": "leastPing"}}],
            "rules": [{"type": "field", "domain": ["geosite:category-ads-all"], "outboundTag": "block"}],
        },
    }
    profiles = parse_subscription_body(json.dumps(xray_doc))
    balancers = [p for p in profiles if p.type == ProfileType.BALANCER]
    members = [p for p in profiles if p.type != ProfileType.BALANCER]
    assert len(balancers) == 1
    assert balancers[0].balancer_strategy == "leastping"
    assert len(balancers[0].balancer_member_keys) == 2
    assert all(m.hidden for m in members)

    singbox_doc = {
        "outbounds": [
            {
                "type": "vless",
                "tag": "SB-VLESS",
                "server": "sb.example.com",
                "server_port": 443,
                "uuid": "11111111-1111-1111-1111-111111111111",
                "tls": {"enabled": True, "server_name": "sb.example.com", "utls": {"enabled": True, "fingerprint": "chrome"}},
            }
        ]
    }
    sb_profiles = parse_subscription_body(json.dumps(singbox_doc))
    assert len(sb_profiles) == 1
    assert sb_profiles[0].remarks == "SB-VLESS"


def test_spoof_headers_and_web_url_validation():
    assert web_url("https://user:pass@example.com") is None
    assert web_url("https://example.com/path") == "https://example.com/path"
    ui = UiSettings(spoof_mode=SpoofMode.HAPP, happ_user_id="12345", happ_hwid="abcdef")
    fp = happ_fingerprint(ui)
    assert fp is not None
    hdrs = build_spoof_headers(fp, "0.11.0-linux")
    assert hdrs["User-Agent"].startswith("Happ/")
    assert hdrs["x-hwid"] == "abcdef"


def test_parse_xray_wireguard_preserves_tag_and_deeplink_variants(tmp_path):
    from chumpy_linux.core.subscription_service import SubscriptionService, parse_chumpy_deeplink
    from chumpy_linux.core.storage import ChumpyStorage

    wg_doc = {
        "outbounds": [
            {
                "tag": "WG-Finland",
                "protocol": "wireguard",
                "settings": {
                    "secretKey": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
                    "address": ["10.0.0.2/32"],
                    "mtu": 1420,
                    "peers": [
                        {
                            "publicKey": "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=",
                            "endpoint": "198.51.100.9:51820",
                        }
                    ],
                },
            }
        ]
    }
    wg_profs = parse_subscription_body(json.dumps(wg_doc))
    assert len(wg_profs) == 1
    assert wg_profs[0].remarks == "WG-Finland"

    assert (
        parse_chumpy_deeplink("CHUMPY://ADD/https%3A%2F%2Fsub.example.com%2Fcfg%3Fx%3D1")
        == "https://sub.example.com/cfg?x=1"
    )
    assert parse_chumpy_deeplink("chumpy://add/vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443#N") == (
        "vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443#N"
    )

    store = ChumpyStorage(tmp_path / "d", tmp_path / "c")
    svc = SubscriptionService(store)
    added = svc.import_text("vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443#Manual1")
    assert len(added) == 1
    assert store.count_manual_profiles() == 1
    store.close()

