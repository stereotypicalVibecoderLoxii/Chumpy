"""Tests for StatsTracker, LogRing, QR generation/decoding, and live SOCKS5 probing."""

import http.server
import socket
import subprocess
import threading
import time
from pathlib import Path

from chumpy_linux.core.latency import find_free_ports, probe_via_socks5
from chumpy_linux.core.wayland import decode_qr_from_image, generate_qr_png
from chumpy_linux.core.xray_stats import LogRing, StatsTracker


def test_stats_tracker_deltas_and_loss_warning():
    tracker = StatsTracker()
    t0 = 1_700_000_000_000
    tracker.reset_for_connect(t0)
    rx_d, tx_d = tracker.ingest_cumulative(1024, 512, t0 + 1000)
    assert (rx_d, tx_d) == (1024, 512)
    assert tracker.session_rx == 1024
    assert tracker.session_tx == 512

    # Simulated core restart resetting counters.
    rx_d2, tx_d2 = tracker.ingest_cumulative(200, 100, t0 + 2000)
    assert (rx_d2, tx_d2) == (200, 100)
    assert tracker.session_rx == 1224

    tracker.record_probe(True, t0 + 5_000)
    tracker.record_probe(False, t0 + 10_000)
    assert len(tracker.loss_buckets()) == 2
    assert tracker.last_rx_bps > 0
    tracker.mark_disconnected(t0 + 11_000)
    assert tracker.last_rx_bps == 0.0
    assert tracker.last_tx_bps == 0.0
    loss = tracker.recent_loss_percent(t0 + 10_000)
    assert loss is not None and loss >= 50.0


def test_log_ring_truncates_capacity():
    ring = LogRing(max_lines=3)
    for i in range(5):
        ring.append(f"line-{i}\n")
    assert ring.text() == "line-2\nline-3\nline-4"


def test_qr_roundtrip(tmp_path):
    qr_path = generate_qr_png("vless://test@example.com:443#Demo", tmp_path / "qr.png")
    assert qr_path.is_file()
    decoded = decode_qr_from_image(qr_path)
    assert decoded == "vless://test@example.com:443#Demo"


def test_local_socks_probe_against_xray(tmp_path):
    xray_bin = Path(__file__).resolve().parent.parent / "bin" / "xray"
    if not xray_bin.is_file():
        return

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204)
            self.end_headers()

        def log_message(self, fmt, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv_port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    socks_port = find_free_ports(1)[0]
    cfg = tmp_path / "socks.json"
    cfg.write_text(
        f'{{"inbounds":[{{"tag":"s","listen":"127.0.0.1","port":{socks_port},"protocol":"socks","settings":{{"auth":"noauth"}}}}],"outbounds":[{{"tag":"d","protocol":"freedom"}}]}}'
    )
    proc = subprocess.Popen([str(xray_bin), "run", "-c", str(cfg)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", socks_port), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.05)
        ms = probe_via_socks5(socks_port, f"http://127.0.0.1:{srv_port}/generate_204", timeout=3.0)
        assert ms is not None and ms >= 1
    finally:
        proc.terminate()
        proc.wait(timeout=2)
        srv.shutdown()
        srv.server_close()


def test_stats_tracker_thread_safety():
    tracker = StatsTracker()
    tracker.reset_for_connect()
    errors: list[Exception] = []
    stop = threading.Event()

    def writer():
        i = 0
        try:
            while not stop.is_set():
                i += 1
                now = int(time.time() * 1000) + i * 16_000
                tracker.ingest_cumulative(i * 100, i * 50, now_ms=now)
                tracker.record_probe(i % 2 == 0, now_ms=now)
        except Exception as exc:
            errors.append(exc)

    def reader():
        try:
            while not stop.is_set():
                _ = tracker.traffic_samples()
                _ = tracker.loss_buckets()
                _ = tracker.recent_loss_percent()
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=writer)
    t2 = threading.Thread(target=reader)
    t1.start()
    t2.start()
    time.sleep(0.25)
    stop.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert errors == []


def test_probe_via_socks5_tls_stall_does_not_hang():
    """Cancelling an in-flight TLS handshake over SOCKS5 must abort promptly without hanging wait_closed."""
    import asyncio

    async def _run():
        async def _fake_socks(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            try:
                await reader.readexactly(3)
                writer.write(b"\x05\x00")
                await writer.drain()
                hdr = await reader.readexactly(4)
                if hdr[3] == 3:
                    ln = (await reader.readexactly(1))[0]
                    await reader.readexactly(ln + 2)
                writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                await asyncio.sleep(10)
            except Exception:
                pass
            finally:
                writer.close()

        srv = await asyncio.start_server(_fake_socks, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        try:
            t0 = time.monotonic()
            from chumpy_linux.core.latency import probe_via_socks5_async

            res = await probe_via_socks5_async(port, "https://example.com/generate_204", timeout=0.4)
            elapsed = time.monotonic() - t0
            assert res is None
            assert elapsed < 1.2, f"probe stalled for {elapsed:.2f}s"
        finally:
            srv.close()

    asyncio.run(_run())


def test_measure_profiles_batch_isolates_invalid_profile(tmp_path):
    """One invalid profile must not prevent batch ping from measuring valid profiles."""
    xray_bin = Path(__file__).resolve().parent.parent / "bin" / "xray"
    assets_geo = Path(__file__).resolve().parent.parent / "assets" / "geo"
    if not xray_bin.is_file():
        return

    from chumpy_linux.core.latency import measure_profiles_batch
    from chumpy_linux.core.models import Profile, ProfileType

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204)
            self.end_headers()

        def log_message(self, fmt, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv_port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    # Working direct relay outbound + valid local SOCKS5 test server via second xray outbound
    socks_port = find_free_ports(1)[0]
    upstream_cfg = tmp_path / "upstream.json"
    upstream_cfg.write_text(
        f'{{"inbounds":[{{"tag":"s","listen":"127.0.0.1","port":{socks_port},"protocol":"socks","settings":{{"auth":"noauth"}}}}],"outbounds":[{{"tag":"d","protocol":"freedom"}}]}}'
    )
    up_proc = subprocess.Popen([str(xray_bin), "run", "-c", str(upstream_cfg)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", socks_port), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.05)

        valid_prof = Profile(
            id="good",
            type=ProfileType.SOCKS,
            remarks="Good",
            server="127.0.0.1",
            server_port=socks_port,
        ).with_link_key()
        bad_prof = Profile(
            id="bad",
            type=ProfileType.VLESS,
            remarks="Bad",
            server="198.51.100.1",
            server_port=443,
            password="",
            security="none",
        ).with_link_key()

        results = measure_profiles_batch(
            [bad_prof, valid_prof],
            xray_bin=xray_bin,
            runtime_assets=tmp_path / "assets",
            bundled_assets=assets_geo,
            test_url=f"http://127.0.0.1:{srv_port}/generate_204",
            timeout=2.0,
        )
        assert results["bad"] is None
        assert results["good"] is not None and results["good"] >= 1
    finally:
        up_proc.terminate()
        up_proc.wait(timeout=2)
        srv.shutdown()
        srv.server_close()


def test_stats_tracker_prunes_to_5_minute_window():
    from chumpy_linux.core.xray_stats import WINDOW_MS

    assert WINDOW_MS == 5 * 60 * 1000
    tracker = StatsTracker()
    t0 = 1_700_000_000_000
    tracker.reset_for_connect(t0)
    tracker.ingest_cumulative(5_000, 1_000, t0 + 5_000)
    tracker.record_probe(True, t0 + 5_000)
    assert len(tracker.traffic_samples()) == 1
    assert len(tracker.loss_buckets()) == 1

    # Advance past 5m window: old samples are evicted to keep memory minimal.
    tracker.ingest_cumulative(10_000, 2_000, t0 + WINDOW_MS + 10_000)
    tracker.record_probe(True, t0 + WINDOW_MS + 10_000)
    samples = tracker.traffic_samples()
    losses = tracker.loss_buckets()
    assert len(samples) == 1
    assert samples[0].timestamp_ms > t0 + WINDOW_MS
    assert len(losses) == 1



