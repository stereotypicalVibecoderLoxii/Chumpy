"""Tests for GeoSite/GeoIP protobuf parsing, filtering, and real Xray config validation."""

import json
import subprocess
from pathlib import Path

from chumpy_linux.core.geodata import filter_categories, prepare_config_geodata, read_categories
from chumpy_linux.core.models import ConnectionSettings, Profile, ProfileType, RoutingMode, TunnelMode
from chumpy_linux.core.xray_config import build_full_config

ASSETS_GEO = Path(__file__).resolve().parent.parent / "assets" / "geo"
XRAY_BIN = Path(__file__).resolve().parent.parent / "bin" / "xray"


def test_read_and_filter_bundled_geodata(tmp_path):
    geosite = ASSETS_GEO / "geosite.dat"
    geoip = ASSETS_GEO / "geoip.dat"
    assert geosite.is_file() and geoip.is_file()

    sites = read_categories(geosite)
    ips = read_categories(geoip)
    assert "PRIVATE" in sites
    assert "CATEGORY-RU" in sites
    assert "RU" in ips
    assert "PRIVATE" in ips

    filtered = tmp_path / "sel.dat"
    present = filter_categories(geosite, filtered, {"category-ru", "private"})
    assert present == {"CATEGORY-RU", "PRIVATE"}
    assert set(read_categories(filtered)) == {"CATEGORY-RU", "PRIVATE"}


def test_real_xray_accepts_generated_tun_proxy_and_mixed_configs(tmp_path):
    if not XRAY_BIN.is_file():
        return
    p = Profile(
        id="v1",
        type=ProfileType.VLESS,
        remarks="FI",
        server="198.51.100.5",
        server_port=443,
        password="11111111-1111-1111-1111-111111111111",
        method="none",
        network="ws",
        path="/ws",
        host="cdn.test",
        security="tls",
        sni="cdn.test",
    ).with_link_key()

    runtime_assets = tmp_path / "assets"
    for mode in (TunnelMode.TUN, TunnelMode.PROXY, TunnelMode.MIXED):
        raw = build_full_config(
            p,
            ConnectionSettings(tunnel_mode=mode, routing_mode=RoutingMode.BYPASS_RU),
            api_port=18085,
        )
        prepared = prepare_config_geodata(raw, runtime_assets, ASSETS_GEO)
        cfg_file = tmp_path / f"{mode.value}.json"
        cfg_file.write_text(prepared, encoding="utf-8")
        res = subprocess.run(
            [str(XRAY_BIN), "run", "-test", "-c", str(cfg_file)],
            env={"XRAY_LOCATION_ASSET": str(runtime_assets)},
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{mode} failed: {res.stdout}\n{res.stderr}"
