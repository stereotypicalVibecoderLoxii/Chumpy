"""Subscription fetching, logo caching, remote routing, and manual config imports."""

from __future__ import annotations

import hashlib
import os
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

from .geodata_sources import from_routing_body, merge_sources, web_url
from .models import Profile, Subscription
from .spoof import build_spoof_headers, happ_fingerprint, override_fingerprint
from .storage import ChumpyStorage
from .subscription_headers import SubscriptionMetadata, parse_response_metadata
from .subscription_parser import is_nested_subscription_url, parse_subscription_body

MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_LOGO_BYTES = 2 * 1024 * 1024


def parse_chumpy_deeplink(raw: str) -> str | None:
    """Extract subscription HTTP(S) URL or proxy share link from chumpy://add/<target>."""
    text = raw.strip()
    low = text.lower()
    for prefix in ("chumpy://add/", "chumpy://import/"):
        if low.startswith(prefix):
            target = text[len(prefix) :].strip()
            if not target:
                return None
            decoded = unquote(target).strip() if "://" not in target else target
            w = web_url(decoded)
            if w is not None:
                return w
            if "://" in decoded:
                return decoded
            return None
    return None


def _session_with_proxy(socks_port: int | None) -> requests.Session:
    sess = requests.Session()
    if socks_port and 1 <= socks_port <= 65535:
        proxy_url = f"socks5h://127.0.0.1:{socks_port}"
        sess.proxies = {"http": proxy_url, "https": proxy_url}
    return sess


def fetch_url_bytes(
    url: str,
    headers: dict[str, str],
    socks_port: int | None = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
    timeout: float = 20.0,
) -> tuple[int, dict[str, list[str]], bytes]:
    with _session_with_proxy(socks_port) as sess:
        resp = sess.get(url, headers=headers, timeout=timeout, stream=True)
        resp.raise_for_status()
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("Response exceeds maximum allowed size")
            chunks.append(chunk)
        hdrs = {k: [v] for k, v in resp.headers.items()}
        return resp.status_code, hdrs, b"".join(chunks)


def download_file(
    url: str,
    dest: Path,
    socks_port: int | None = None,
    max_bytes: int = 64 * 1024 * 1024,
) -> None:
    _, _, data = fetch_url_bytes(
        url,
        headers={"User-Agent": "Chumpy/1.0 (Linux)"},
        socks_port=socks_port,
        max_bytes=max_bytes,
        timeout=45.0,
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


class SubscriptionService:
    """Coordinates fetching, metadata/logo caching, and importing configs into storage."""

    def __init__(self, storage: ChumpyStorage) -> None:
        self.storage = storage

    def add_subscription(
        self, url: str, name: str | None = None, socks_port: int | None = None
    ) -> Subscription:
        cleaned = web_url(url)
        if cleaned is None:
            raise ValueError("Invalid HTTP(S) subscription URL")

        now_ms = int(time.time() * 1000)
        fallback_name = name or (urlsplit(cleaned).hostname or "Subscription")
        sub = Subscription(
            id=str(uuid.uuid4()),
            name=fallback_name,
            url=cleaned,
            created_at=now_ms,
        )
        self.storage.upsert_subscription(sub)
        try:
            return self.refresh_subscription(sub.id, socks_port=socks_port)
        except Exception:
            self.storage.delete_subscription(sub.id)
            raise

    def refresh_subscription(
        self, sub_id: str, socks_port: int | None = None
    ) -> Subscription:
        sub = self.storage.get_subscription(sub_id)
        if sub is None:
            raise ValueError("Subscription not found")

        now_ms = int(time.time() * 1000)
        ui = self.storage.load_ui_settings()
        global_fp = happ_fingerprint(ui)
        fp = override_fingerprint(global_fp, sub.request_settings, global_fp)
        headers = build_spoof_headers(fp)

        try:
            meta, profiles = self._fetch_with_nested(sub.url, headers, socks_port)
            if not profiles:
                raise ValueError("Subscription returned no valid servers")

            # Fetch remote routing profile if header pointed to one.
            merged_sources = meta.geodata_sources
            if meta.routing_profile_url:
                try:
                    _, _, r_bytes = fetch_url_bytes(
                        meta.routing_profile_url, headers=headers, socks_port=socks_port
                    )
                    remote_sources = from_routing_body(r_bytes.decode("utf-8", errors="replace"))
                    if remote_sources:
                        merged_sources = merge_sources(merged_sources, remote_sources)
                except Exception:
                    pass

            if merged_sources:
                profiles = [
                    replace(
                        p,
                        geodata_sources=merge_sources(merged_sources, p.geodata_sources),
                    )
                    for p in profiles
                ]

            logo_path = self._refresh_logo(sub, meta.logo_url, headers, socks_port)
            self.storage.replace_subscription_profiles(sub.id, profiles)

            updated = replace(
                sub,
                name=meta.title or sub.name or (urlsplit(sub.url).hostname or "Subscription"),
                last_update_attempt=now_ms,
                last_update_success=now_ms,
                update_interval_hours=meta.update_interval_hours or sub.update_interval_hours,
                upload_bytes=meta.upload_bytes,
                download_bytes=meta.download_bytes,
                total_bytes=meta.total_bytes,
                expire_epoch_seconds=meta.expire_epoch_seconds,
                last_error=None,
                logo_path=logo_path,
                support_url=meta.support_url,
                web_page_url=meta.web_page_url,
                announcement=meta.announcement,
            )
            self.storage.upsert_subscription(updated)
            return updated
        except Exception as exc:
            failed = replace(
                sub,
                last_update_attempt=now_ms,
                last_error=str(exc) or exc.__class__.__name__,
            )
            self.storage.upsert_subscription(failed)
            raise

    def _fetch_with_nested(
        self, url: str, headers: dict[str, str], socks_port: int | None
    ) -> tuple[SubscriptionMetadata, list[Profile]]:
        _, hdrs, body_bytes = fetch_url_bytes(url, headers=headers, socks_port=socks_port)
        text = body_bytes.decode("utf-8", errors="replace")
        meta = parse_response_metadata(hdrs, text)
        nested = is_nested_subscription_url(text)
        if nested and web_url(nested):
            _, nested_hdrs, nested_bytes = fetch_url_bytes(
                nested, headers=headers, socks_port=socks_port
            )
            nested_text = nested_bytes.decode("utf-8", errors="replace")
            nested_meta = parse_response_metadata(nested_hdrs, nested_text)
            meta = self._merge_metadata(meta, nested_meta)
            return meta, parse_subscription_body(nested_text)
        return meta, parse_subscription_body(text)

    @staticmethod
    def _merge_metadata(outer: SubscriptionMetadata, inner: SubscriptionMetadata) -> SubscriptionMetadata:
        return SubscriptionMetadata(
            title=outer.title or inner.title,
            upload_bytes=outer.upload_bytes or inner.upload_bytes,
            download_bytes=outer.download_bytes or inner.download_bytes,
            total_bytes=outer.total_bytes or inner.total_bytes,
            expire_epoch_seconds=outer.expire_epoch_seconds or inner.expire_epoch_seconds,
            update_interval_hours=outer.update_interval_hours or inner.update_interval_hours,
            geodata_sources=merge_sources(inner.geodata_sources, outer.geodata_sources),
            routing_profile_url=outer.routing_profile_url or inner.routing_profile_url,
            logo_url=outer.logo_url or inner.logo_url,
            support_url=outer.support_url or inner.support_url,
            web_page_url=outer.web_page_url or inner.web_page_url,
            announcement=outer.announcement or inner.announcement,
        )

    def _refresh_logo(
        self,
        sub: Subscription,
        logo_url: str | None,
        headers: dict[str, str],
        socks_port: int | None,
    ) -> str | None:
        cleaned = web_url(logo_url or "")
        if cleaned is None:
            if sub.logo_path:
                Path(sub.logo_path).unlink(missing_ok=True)
            return None
        try:
            _, hdrs, data = fetch_url_bytes(
                cleaned,
                headers={"User-Agent": headers.get("User-Agent", "Chumpy/1.0")},
                socks_port=socks_port,
                max_bytes=MAX_LOGO_BYTES,
                timeout=15.0,
            )
            ctype = (hdrs.get("content-type") or hdrs.get("Content-Type") or [""])[0].lower()
            is_svg = "svg" in ctype or data.lstrip()[:20].startswith((b"<svg", b"<?xml"))
            ext = ".svg" if is_svg else ".img"
            digest = hashlib.sha256(cleaned.encode()).hexdigest()[:12]
            path = self.storage.logos_dir / f"{sub.id}-{digest}{ext}"
            tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            try:
                tmp.write_bytes(data)
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            if sub.logo_path and sub.logo_path != str(path):
                Path(sub.logo_path).unlink(missing_ok=True)
            return str(path)
        except Exception:
            # Keep previous cached logo on transient failure.
            return sub.logo_path if (sub.logo_path and Path(sub.logo_path).is_file()) else None

    def import_text(self, text: str) -> list[Profile]:
        """Parse pasted share links, WireGuard conf, Clash YAML, or Xray JSON into standalone."""
        profiles = parse_subscription_body(text)
        if not profiles:
            raise ValueError("No valid server configurations found")
        return self.storage.add_manual_profiles(profiles)
