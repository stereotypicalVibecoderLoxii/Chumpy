"""Isolated batch latency probing and live tunnel delay measurement."""

from __future__ import annotations

import asyncio
import socket
import ssl
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from .geodata import ensure_bundled_assets
from .models import Profile, ProfileType
from .xray_config import build_batch_probe_config

DEFAULT_TEST_URL = "https://www.gstatic.com/generate_204"
BACKUP_TEST_URL = "https://cp.cloudflare.com/generate_204"


def find_free_ports(count: int) -> list[int]:
    sockets: list[socket.socket] = []
    ports: list[int] = []
    try:
        for _ in range(count):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))
            sockets.append(s)
            ports.append(s.getsockname()[1])
    finally:
        for s in sockets:
            s.close()
    return ports


async def probe_via_socks5_async(
    socks_port: int, url: str, timeout: float = 5.0
) -> int | None:
    """Measure HTTP(S) round-trip latency (ms) over a local SOCKS5 port using pure asyncio."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = parts.hostname or ""
    if not host or scheme not in ("http", "https"):
        return None
    port = parts.port or (443 if scheme == "https" else 80)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"

    async def _attempt() -> int:
        t0 = time.monotonic()
        reader, writer = await asyncio.open_connection("127.0.0.1", socks_port)
        try:
            writer.write(b"\x05\x01\x00")
            await writer.drain()
            greeting = await reader.readexactly(2)
            if greeting != b"\x05\x00":
                raise OSError("SOCKS5 handshake rejected")

            host_bytes = host.encode("idna")
            req = (
                b"\x05\x01\x00\x03"
                + bytes([len(host_bytes)])
                + host_bytes
                + struct.pack("!H", port)
            )
            writer.write(req)
            await writer.drain()
            rep = await reader.readexactly(4)
            if rep[1] != 0:
                raise OSError(f"SOCKS5 connect error {rep[1]}")
            atyp = rep[3]
            if atyp == 1:
                await reader.readexactly(6)
            elif atyp == 3:
                ln = (await reader.readexactly(1))[0]
                await reader.readexactly(ln + 2)
            elif atyp == 4:
                await reader.readexactly(18)

            if scheme == "https":
                ctx = ssl.create_default_context()
                await writer.start_tls(ctx, server_hostname=host)

            http_req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                f"User-Agent: Chumpy/1.0\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            writer.write(http_req)
            await writer.drain()
            status_line = await reader.readline()
            if not status_line.startswith(b"HTTP/"):
                raise OSError("Invalid HTTP response")
            return max(1, int((time.monotonic() - t0) * 1000))
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    try:
        return await asyncio.wait_for(_attempt(), timeout=timeout)
    except Exception:
        return None


def probe_via_socks5(
    socks_port: int, url: str = DEFAULT_TEST_URL, timeout: float = 5.0
) -> int | None:
    """Measure delay via local SOCKS5 with Cloudflare fallback for default test URL."""

    async def _run() -> int | None:
        ms = await probe_via_socks5_async(socks_port, url, timeout=timeout)
        if ms is None and url == DEFAULT_TEST_URL:
            ms = await probe_via_socks5_async(socks_port, BACKUP_TEST_URL, timeout=timeout)
        return ms

    return asyncio.run(_run())


def measure_profiles_batch(
    profiles: list[Profile],
    xray_bin: Path,
    runtime_assets: Path,
    bundled_assets: Path,
    test_url: str = DEFAULT_TEST_URL,
    resolver=None,
    timeout: float = 5.5,
) -> dict[str, int | None]:
    """Measure real latency for concrete profiles and balancers via ephemeral Xray instance."""
    if not xray_bin.is_file() or not profiles:
        return {}
    ensure_bundled_assets(bundled_assets, runtime_assets)

    concrete: list[Profile] = []
    balancer_map: dict[str, list[Profile]] = {}
    seen_ids: set[str] = set()

    for p in profiles:
        if p.type == ProfileType.NAIVE:
            continue
        if p.type == ProfileType.BALANCER:
            members = [
                m
                for m in (resolver(p) if resolver else [])
                if m.type not in (ProfileType.BALANCER, ProfileType.NAIVE)
            ]
            balancer_map[p.id] = members
            for m in members:
                if m.id not in seen_ids:
                    seen_ids.add(m.id)
                    concrete.append(m)
        else:
            if p.id not in seen_ids:
                seen_ids.add(p.id)
                concrete.append(p)

    if not concrete:
        return {p.id: None for p in profiles}

    ports = find_free_ports(len(concrete))
    targets = list(zip(concrete, ports))
    cfg_json = build_batch_probe_config(targets)

    results_by_id: dict[str, int | None] = {}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        tf.write(cfg_json)
        cfg_path = Path(tf.name)

    proc = subprocess.Popen(
        [str(xray_bin), "run", "-c", str(cfg_path)],
        env={"XRAY_LOCATION_ASSET": str(runtime_assets)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(("127.0.0.1", ports[0]), timeout=0.15):
                    break
            except OSError:
                time.sleep(0.05)

        async def _probe_all() -> None:
            sem = asyncio.Semaphore(25)

            async def _one(prof: Profile, port: int) -> None:
                async with sem:
                    ms = await probe_via_socks5_async(port, test_url, timeout=timeout)
                    if ms is None and test_url == DEFAULT_TEST_URL:
                        ms = await probe_via_socks5_async(port, BACKUP_TEST_URL, timeout=timeout)
                    results_by_id[prof.id] = ms

            await asyncio.gather(*(_one(p, prt) for p, prt in targets))

        asyncio.run(_probe_all())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        cfg_path.unlink(missing_ok=True)

    for bal_id, members in balancer_map.items():
        delays = [results_by_id.get(m.id) for m in members]
        valid = [d for d in delays if d is not None]
        results_by_id[bal_id] = min(valid) if valid else None

    for p in profiles:
        results_by_id.setdefault(p.id, None)
    return results_by_id
