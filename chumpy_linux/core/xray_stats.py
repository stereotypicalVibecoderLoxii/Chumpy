"""Xray StatsService querying and 15-minute traffic/loss window tracking."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from .models import LossBucket, TrafficSample

WINDOW_MS = 5 * 60 * 1000
BUCKET_MS = 5 * 1000


def query_xray_outbound_totals(xray_bin: Path, api_port: int) -> tuple[int, int] | None:
    """Query cumulative (rx_bytes, tx_bytes) for proxy* outbounds via xray api statsquery."""
    if api_port <= 0 or not xray_bin.is_file():
        return None
    try:
        res = subprocess.run(
            [
                str(xray_bin),
                "api",
                "statsquery",
                f"--server=127.0.0.1:{api_port}",
                "-pattern",
                "outbound>>>proxy",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        payload = json.loads(res.stdout)
    except Exception:
        return None

    rx = 0
    tx = 0
    for item in payload.get("stat") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        val = int(item.get("value") or 0)
        parts = name.split(">>>")
        if len(parts) == 4 and parts[0] == "outbound" and parts[2] == "traffic":
            tag = parts[1]
            if tag == "proxy" or tag.startswith("proxy-"):
                if parts[3] == "downlink":
                    rx += val
                elif parts[3] == "uplink":
                    tx += val
    return rx, tx


class StatsTracker:
    """Thread-safe tracker for live session bytes, 15m traffic speed, and 15m packet loss."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._last_cum_rx = 0
        self._last_cum_tx = 0
        self._last_sample_ms = 0
        self.session_rx = 0
        self.session_tx = 0
        self.last_rx_bps = 0.0
        self.last_tx_bps = 0.0
        self._traffic_buckets: dict[int, list[float]] = {}
        self._loss_buckets: dict[int, list[int]] = {}
        self.frozen_at_ms: int | None = None
        self.connected_at_ms: int | None = None
        self.last_duration_ms: int = 0

    def reset_for_connect(self, now_ms: int | None = None) -> None:
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        with self._lock:
            self._last_cum_rx = 0
            self._last_cum_tx = 0
            self._last_sample_ms = now
            self.session_rx = 0
            self.session_tx = 0
            self.last_rx_bps = 0.0
            self.last_tx_bps = 0.0
            self._traffic_buckets.clear()
            self._loss_buckets.clear()
            self.frozen_at_ms = None
            self.connected_at_ms = now
            self.last_duration_ms = 0

    def mark_disconnected(self, now_ms: int | None = None) -> None:
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        with self._lock:
            self.frozen_at_ms = now
            self.last_rx_bps = 0.0
            self.last_tx_bps = 0.0
            if self.connected_at_ms is not None:
                self.last_duration_ms = max(0, now - self.connected_at_ms)

    def ingest_cumulative(self, cum_rx: int, cum_tx: int, now_ms: int | None = None) -> tuple[int, int]:
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        with self._lock:
            if cum_rx < self._last_cum_rx or cum_tx < self._last_cum_tx:
                # Core restarted; rebase deltas safely.
                rx_delta = max(0, cum_rx)
                tx_delta = max(0, cum_tx)
            else:
                rx_delta = cum_rx - self._last_cum_rx
                tx_delta = cum_tx - self._last_cum_tx

            self._last_cum_rx = cum_rx
            self._last_cum_tx = cum_tx
            self.session_rx += rx_delta
            self.session_tx += tx_delta

            elapsed_s = max(0.25, (now - self._last_sample_ms) / 1000.0) if self._last_sample_ms else 1.0
            self._last_sample_ms = now
            rx_bps = rx_delta / elapsed_s
            tx_bps = tx_delta / elapsed_s
            self.last_rx_bps = rx_bps
            self.last_tx_bps = tx_bps
            bucket_ts = (now // BUCKET_MS) * BUCKET_MS + BUCKET_MS // 2
            entry = self._traffic_buckets.setdefault(bucket_ts, [0.0, 0.0, 0.0])
            entry[0] += rx_delta
            entry[1] += tx_delta
            entry[2] += elapsed_s
            self._prune(now)
            return rx_delta, tx_delta

    def record_probe(self, success: bool, now_ms: int | None = None) -> None:
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        with self._lock:
            bucket_ts = (now // BUCKET_MS) * BUCKET_MS + BUCKET_MS // 2
            entry = self._loss_buckets.setdefault(bucket_ts, [0, 0])
            entry[0] += 1
            if not success:
                entry[1] += 1
            self._prune(now)

    def _prune(self, now_ms: int) -> None:
        cutoff = now_ms - WINDOW_MS
        for k in [k for k in self._traffic_buckets if k < cutoff]:
            del self._traffic_buckets[k]
        for k in [k for k in self._loss_buckets if k < cutoff]:
            del self._loss_buckets[k]

    def traffic_samples(self) -> list[TrafficSample]:
        with self._lock:
            return [
                TrafficSample(
                    timestamp_ms=ts,
                    rx_bps=vals[0] / max(0.5, vals[2]),
                    tx_bps=vals[1] / max(0.5, vals[2]),
                )
                for ts, vals in sorted(self._traffic_buckets.items())
            ]

    def loss_buckets(self) -> list[LossBucket]:
        with self._lock:
            return [
                LossBucket(timestamp_ms=ts, sent=vals[0], lost=vals[1])
                for ts, vals in sorted(self._loss_buckets.items())
            ]

    def recent_loss_percent(self, now_ms: int | None = None) -> float | None:
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        cutoff = now - 2 * 60 * 1000
        sent = 0
        lost = 0
        with self._lock:
            for ts, vals in self._loss_buckets.items():
                if ts >= cutoff:
                    sent += vals[0]
                    lost += vals[1]
        if sent < 2:
            return None
        pct = lost / sent * 100.0
        return pct if pct >= 5.0 else None


class LogRing:
    """Thread-safe bounded circular buffer for Xray core log lines."""

    def __init__(self, max_lines: int = 1000) -> None:
        self._lock = threading.RLock()
        self._lines: deque[str] = deque(maxlen=max_lines)

    def append(self, line: str) -> None:
        text = line.rstrip("\r\n")
        if text:
            with self._lock:
                self._lines.append(text[:2048])

    def text(self) -> str:
        with self._lock:
            return "\n".join(self._lines)

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()
