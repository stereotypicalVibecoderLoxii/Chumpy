"""Tests for share-link parsers (vless, vmess, trojan, ss, socks, http, hy2, wg)."""

from chumpy_linux.core.link_parsers import parse_http_proxy, parse_link, parse_wireguard_conf
from chumpy_linux.core.models import ProfileType


def test_parse_vless_reality_xhttp():
    link = (
        "vless://11111111-1111-1111-1111-111111111111@example.com:443"
        "?type=xhttp&security=reality&pbk=PUBKEY&fp=chrome&sni=cdn.example.com"
        "&sid=ab12&spx=%2F&mode=packet-up&path=%2Fxh#🇩🇪%20Frankfurt"
    )
    p = parse_link(link)
    assert p is not None
    assert p.type == ProfileType.VLESS
    assert p.server == "example.com"
    assert p.server_port == 443
    assert p.password == "11111111-1111-1111-1111-111111111111"
    assert p.network == "xhttp"
    assert p.security == "reality"
    assert p.public_key == "PUBKEY"
    assert p.fingerprint == "chrome"
    assert p.sni == "cdn.example.com"
    assert p.short_id == "ab12"
    assert p.spider_x == "/"
    assert p.mode == "packet-up"
    assert p.path == "/xh"
    assert p.remarks == "🇩🇪 Frankfurt"
    assert p.source_link == link


def test_parse_vmess_json_qr():
    import base64, json

    payload = {
        "v": "2",
        "ps": "🇫🇮 Helsinki",
        "add": "hel.example.net",
        "port": "443",
        "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "scy": "auto",
        "net": "ws",
        "host": "ws.example.net",
        "path": "/ws",
        "tls": "tls",
        "sni": "ws.example.net",
        "alpn": "h2,http/1.1",
        "fp": "firefox",
    }
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    p = parse_link(f"vmess://{encoded}")
    assert p is not None
    assert p.type == ProfileType.VMESS
    assert p.remarks == "🇫🇮 Helsinki"
    assert p.server == "hel.example.net"
    assert p.server_port == 443
    assert p.network == "ws"
    assert p.security == "tls"
    assert p.alpn == "h2,http/1.1"


def test_parse_trojan_and_hysteria2():
    tr = parse_link("trojan://secret@tr.example.com:443?sni=tr.example.com&fp=chrome#Trojan")
    assert tr is not None
    assert tr.type == ProfileType.TROJAN
    assert tr.security == "tls"
    assert tr.password == "secret"

    hy = parse_link(
        "hy2://authpass@hy.example.com:8443/?obfs=salamander&obfs-password=obfspw"
        "&mport=20000-30000&mportinterval=20&sni=hy.example.com&insecure=1#Hy2"
    )
    assert hy is not None
    assert hy.type == ProfileType.HYSTERIA2
    assert hy.network == "hysteria"
    assert hy.security == "tls"
    assert hy.obfs_password == "obfspw"
    assert hy.port_hopping == "20000-30000"
    assert hy.port_hopping_interval == "20"
    assert hy.allow_insecure is True


def test_parse_shadowsocks_sip002_and_legacy():
    import base64

    creds = base64.urlsafe_b64encode(b"aes-256-gcm:pass123").decode().rstrip("=")
    ss1 = parse_link(f"ss://{creds}@1.2.3.4:8388?plugin=obfs-local%3Bobfs%3Dhttp%3Bobfs-host%3Dcdn.test#SS1")
    assert ss1 is not None
    assert ss1.type == ProfileType.SHADOWSOCKS
    assert ss1.method == "aes-256-gcm"
    assert ss1.password == "pass123"
    assert ss1.header_type == "http"
    assert ss1.host == "cdn.test"

    legacy = base64.b64encode(b"chacha20-ietf-poly1305:pw@[2001:db8::1]:9000").decode()
    ss2 = parse_link(f"ss://{legacy}#IPv6SS")
    assert ss2 is not None
    assert ss2.server == "2001:db8::1"
    assert ss2.server_port == 9000


def test_parse_wireguard_uri_and_conf():
    wg = parse_link(
        "wireguard://PRIVKEY@198.51.100.1:51820?address=172.16.0.2/32"
        "&publickey=PUBKEY&presharedkey=PSK&mtu=1280&reserved=1,2,3#WG"
    )
    assert wg is not None
    assert wg.type == ProfileType.WIREGUARD
    assert wg.wg_secret_key == "PRIVKEY"
    assert wg.public_key == "PUBKEY"
    assert wg.wg_preshared_key == "PSK"
    assert wg.wg_mtu == 1280
    assert wg.wg_reserved == "1,2,3"

    conf = """
    [Interface]
    PrivateKey = PRIVCONF
    Address = 10.0.0.2/32
    MTU = 1380

    [Peer]
    PublicKey = PUBCONF
    Endpoint = [2001:db8::2]:51820
    Reserved = 4,5,6
    """
    wg2 = parse_wireguard_conf(conf)
    assert wg2 is not None
    assert wg2.server == "2001:db8::2"
    assert wg2.server_port == 51820
    assert wg2.wg_secret_key == "PRIVCONF"
    assert wg2.wg_reserved == "4,5,6"


def test_parse_socks_and_http_proxy():
    s = parse_link("socks5://user:pass@127.0.0.1:1080#LocalSocks")
    assert s is not None
    assert s.type == ProfileType.SOCKS
    assert s.username == "user"
    assert s.password == "pass"

    h = parse_http_proxy("https://alice:bob@proxy.example.com:8443#HTTPS")
    assert h is not None
    assert h.type == ProfileType.HTTP
    assert h.security == "tls"
    assert h.username == "alice"
    assert h.password == "bob"


def test_parse_vmess_allow_insecure_variants_and_ss_legacy_plugin():
    import base64
    import json

    for extra in ({"allowInsecure": True}, {"insecure": True}, {"insecure": 1}):
        payload = {
            "v": "2",
            "ps": "Insecure",
            "add": "v.example.com",
            "port": "443",
            "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "net": "tcp",
            "tls": "tls",
            **extra,
        }
        p = parse_link("vmess://" + base64.b64encode(json.dumps(payload).encode()).decode())
        assert p is not None and p.allow_insecure is True

    # Legacy SIP002 / base64 with trailing plugin query must still parse.
    legacy = base64.b64encode(b"aes-256-gcm:secret@1.2.3.4:8388").decode()
    ss = parse_link(f"ss://{legacy}?plugin=obfs-local%3Bobfs%3Dhttp%3Bobfs-host%3Dcdn.test#LegacyPlug")
    assert ss is not None
    assert ss.server == "1.2.3.4"
    assert ss.server_port == 8388
    assert ss.password == "secret"
    assert ss.header_type == "http"
    assert ss.host == "cdn.test"

