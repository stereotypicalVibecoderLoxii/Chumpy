"""Xray GeoSite / GeoIP protobuf parser, category filter, and asset resolver."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import shutil
import time
from pathlib import Path
from typing import Callable

from .geodata_sources import filename_for, parse_sources_safely, valid_filename

MAX_BYTES = 64 * 1024 * 1024
MAX_SOURCE_BYTES = 512 * 1024 * 1024
CACHE_TTL_SEC = 86_400
STALE_PRUNE_SEC = 7 * 86_400

USER_GEOSITE_FILE = "user-geosite.dat"
USER_GEOIP_FILE = "user-geoip.dat"
FALLBACK_GEOSITE_URL = "https://github.com/XTLS/Xray-rules-dat/releases/latest/download/geosite.dat.gz"


def _read_varint(stream: io.BufferedIOBase, eof_ok: bool = False) -> int | None:
    value = 0
    for shift in range(0, 64, 7):
        b = stream.read(1)
        if not b:
            if shift == 0 and eof_ok:
                return None
            raise ValueError("Truncated geodata varint")
        byte = b[0]
        if shift == 63 and byte > 1:
            raise ValueError("Invalid varint")
        value |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return value
    raise ValueError("Invalid varint")


def _varint_len(value: int) -> int:
    n = 1
    while value >= 0x80:
        value >>= 7
        n += 1
    return n


def _write_varint(stream: io.BufferedIOBase, value: int) -> None:
    if value < 0:
        raise ValueError("Negative varint")
    while value >= 0x80:
        stream.write(bytes([(value & 0x7F) | 0x80]))
        value >>= 7
    stream.write(bytes([value]))


def _category_name(payload: bytes) -> str:
    buf = io.BytesIO(payload)
    name: str | None = None
    while buf.tell() < len(payload):
        field = _read_varint(buf)
        assert field is not None
        field_num = field >> 3
        wire = field & 7
        if field_num <= 0:
            raise ValueError("Invalid geodata field")
        if wire == 0:
            _read_varint(buf)
        elif wire == 1:
            if len(buf.read(8)) != 8:
                raise ValueError("Truncated geodata")
        elif wire == 2:
            size = _read_varint(buf)
            assert size is not None
            if size > len(payload) - buf.tell():
                raise ValueError("Truncated geodata")
            if field_num == 1:
                if not (1 <= size <= 256):
                    raise ValueError("Invalid category name size")
                name = buf.read(size).decode("utf-8", errors="strict").upper()
            else:
                buf.seek(size, io.SEEK_CUR)
        elif wire == 5:
            if len(buf.read(4)) != 4:
                raise ValueError("Truncated geodata")
        else:
            raise ValueError("Invalid geodata wire type")
    if not name or not name.strip():
        raise ValueError("Missing geodata category")
    return name


def read_categories(path: Path, max_bytes: int = MAX_SOURCE_BYTES) -> list[str]:
    """Return sorted category names from an Xray geosite.dat or geoip.dat file."""
    result: set[str] = set()
    total = 0
    entries = 0
    with path.open("rb") as raw:
        while True:
            tag = _read_varint(raw, eof_ok=True)
            if tag is None:
                break
            entries += 1
            if entries > 100_000:
                raise ValueError("Too many geodata categories")
            if tag != 10:
                raise ValueError("Invalid geodata container")
            length = _read_varint(raw)
            assert length is not None
            if not (1 <= length <= max_bytes and total + length <= max_bytes):
                raise ValueError("Geodata size limit")
            total += length
            payload = raw.read(length)
            if len(payload) != length:
                raise ValueError("Truncated geodata")
            # Quick parse only needs the category field inside payload.
            result.add(_category_name(payload))
    if not result:
        raise ValueError("Empty geodata")
    return sorted(result)


def filter_categories(source: Path, target: Path, selected: set[str]) -> set[str]:
    """Write a subset of categories into target while keeping valid Xray protobuf envelope."""
    norm = {c.lstrip("!").split("@", 1)[0].upper() for c in selected}
    present: set[str] = set()
    total = 0
    entries = 0
    output_bytes = 0
    with source.open("rb") as src, target.open("wb") as dst:
        while True:
            tag = _read_varint(src, eof_ok=True)
            if tag is None:
                break
            if tag != 10:
                raise ValueError("Invalid geodata container")
            length = _read_varint(src)
            assert length is not None
            if not (1 <= length <= MAX_BYTES and total + length <= MAX_SOURCE_BYTES):
                raise ValueError("Geodata record or database size limit")
            total += length
            entries += 1
            if entries > 1_000_000:
                raise ValueError("Too many geodata categories")
            payload = src.read(length)
            if len(payload) != length:
                raise ValueError("Truncated geodata")
            name = _category_name(payload)
            if name in norm:
                output_bytes += 1 + _varint_len(length) + length
                if output_bytes > MAX_BYTES:
                    raise ValueError("Selected geodata exceeds 64 MiB")
                _write_varint(dst, 10)
                _write_varint(dst, length)
                dst.write(payload)
                present.add(name)
    return present


def ensure_bundled_assets(bundled_dir: Path, runtime_dir: Path) -> None:
    """Copy bundled geoip.dat and geosite.dat into Xray's runtime asset directory."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    for name in ("geoip.dat", "geosite.dat"):
        src = bundled_dir / name
        dst = runtime_dir / name
        if not src.is_file():
            continue
        if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            tmp = runtime_dir / f"{name}.tmp"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)


def _references(config: dict) -> list[tuple[str, str, str]]:
    rules = (config.get("routing") or {}).get("rules") or []
    refs: list[tuple[str, str, str]] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        for key in ("domain", "ip", "source"):
            val = rule.get(key)
            items = val if isinstance(val, list) else ([val] if isinstance(val, str) else [])
            for item in items:
                if not isinstance(item, str):
                    continue
                if item.startswith("geosite:"):
                    refs.append((item, "geosite.dat", item[8:]))
                elif item.startswith("geoip:"):
                    refs.append((item, "geoip.dat", item[6:]))
                elif item.startswith("ext:"):
                    parts = item.split(":", 2)
                    if len(parts) == 3 and valid_filename(parts[1]):
                        refs.append((item, parts[1], parts[2]))
    return refs


def _selected_geodata(catalog: Path, identity: str, cats: set[str], directory: Path) -> Path:
    norm = {c.lstrip("!").split("@", 1)[0].upper() for c in cats}
    id_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    sel_hash = hashlib.sha256((id_hash + ",".join(sorted(norm))).encode("utf-8")).hexdigest()
    selected = directory / f"selected-{sel_hash}.dat"
    if selected.is_file() and 1 <= selected.stat().st_size <= MAX_BYTES:
        try:
            if norm.issubset(set(read_categories(selected, MAX_BYTES))):
                os.utime(selected, None)
                return selected
        except Exception:
            pass
    tmp = directory / f"selected-{sel_hash}.part"
    try:
        present = filter_categories(catalog, tmp, norm)
        missing = norm - present
        if missing:
            raise OSError(f"Geodata categories missing: {', '.join(sorted(missing))}")
        os.replace(tmp, selected)
    finally:
        if tmp.exists():
            tmp.unlink()
    return selected


def prepare_config_geodata(
    config_json: str,
    runtime_dir: Path,
    bundled_dir: Path,
    sources: str = "",
    allow_standard_fallback: bool = False,
    overrides: dict[str, str] | None = None,
    source_overrides: dict[str, str] | None = None,
    fetch_fn: Callable[[str, Path], None] | None = None,
) -> str:
    """Resolve geosite/geoip references onto local files, downloading/filtering when needed."""
    ensure_bundled_assets(bundled_dir, runtime_dir)
    root = json.loads(config_json)
    refs = _references(root)
    if not refs:
        return config_json

    overrides = overrides or {}
    source_overrides = source_overrides or {}
    provider_urls = parse_sources_safely(sources)
    urls = {filename_for(u): u for u in provider_urls.values()}
    urls.update(source_overrides)

    grouped: dict[str, list[tuple[str, str, str]]] = {}
    for ref in refs:
        grouped.setdefault(ref[1], []).append(ref)

    replacements: dict[str, str] = {}
    now = time.time()

    for name, requested in grouped.items():
        cats = {r[2].lstrip("!").split("@", 1)[0].upper() for r in requested}
        custom_name = overrides.get(name)
        if custom_name:
            if not valid_filename(custom_name):
                raise ValueError(f"Invalid custom geodata filename: {custom_name}")
            custom = runtime_dir / custom_name
            if not custom.is_file() or not (1 <= custom.stat().st_size <= MAX_SOURCE_BYTES):
                raise OSError("Custom geodata file is missing or too large")
            st = custom.stat()
            identity = f"{custom_name}:{st.st_size}:{int(st.st_mtime * 1000)}"
            replacements[name] = _selected_geodata(custom, identity, cats, runtime_dir).name
            continue

        custom_url = source_overrides.get(name)
        if custom_url:
            if fetch_fn is None:
                raise OSError("No downloader configured for custom geodata URL")
            src_hash = hashlib.sha256(custom_url.encode("utf-8")).hexdigest()
            catalog = runtime_dir / f"catalog-{src_hash}.dat"
            fresh = (
                catalog.is_file()
                and 1 <= catalog.stat().st_size <= MAX_SOURCE_BYTES
                and 0 <= now - catalog.stat().st_mtime <= CACHE_TTL_SEC
            )
            if not fresh:
                tmp = runtime_dir / f"catalog-{src_hash}.part"
                try:
                    fetch_fn(custom_url, tmp)
                    read_categories(tmp, MAX_SOURCE_BYTES)
                    os.replace(tmp, catalog)
                finally:
                    if tmp.exists():
                        tmp.unlink()
            st = catalog.stat()
            replacements[name] = _selected_geodata(
                catalog, f"{src_hash}:{st.st_size}:{int(st.st_mtime * 1000)}", cats, runtime_dir
            ).name
            continue

        url = urls.get(name)
        if url is None:
            candidate = runtime_dir / name
            available: set[str] = set()
            if candidate.is_file():
                try:
                    available = set(read_categories(candidate, MAX_SOURCE_BYTES))
                except Exception:
                    available = set()
            missing = cats - available
            if not missing:
                continue
            if allow_standard_fallback and name == "geosite.dat":
                url = FALLBACK_GEOSITE_URL
            else:
                raise OSError(f"Missing categories in {name}: {', '.join(sorted(missing))}")

        if fetch_fn is None:
            continue
        pointer = runtime_dir / f"{filename_for(url)}.cache"
        cached: Path | None = None
        if pointer.is_file():
            cname = pointer.read_text(encoding="utf-8").strip()
            if len(cname) <= 180 and valid_filename(cname):
                cached = runtime_dir / cname
        cached_valid = None
        if cached and cached.is_file() and 1 <= cached.stat().st_size <= MAX_BYTES:
            if 0 <= now - cached.stat().st_mtime <= CACHE_TTL_SEC:
                try:
                    if cats.issubset(set(read_categories(cached, MAX_BYTES))):
                        cached_valid = cached
                except Exception:
                    pass
        if cached_valid is not None:
            replacements[name] = cached_valid.name
            continue

        tmp = runtime_dir / f"geodata-{hashlib.sha256(url.encode()).hexdigest()[:12]}.part"
        try:
            fetch_fn(url, tmp)
            if url.endswith(".gz"):
                unpacked = runtime_dir / f"{tmp.name}.unpacked"
                with gzip.open(tmp, "rb") as gz, unpacked.open("wb") as out:
                    shutil.copyfileobj(gz, out)
                os.replace(unpacked, tmp)
            present = set(read_categories(tmp, MAX_BYTES))
            missing = cats - present
            if missing:
                raise OSError(f"Provider geodata missing: {', '.join(sorted(missing))}")
            digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
            target = runtime_dir / f"provider-{digest}.dat"
            if target.exists():
                tmp.unlink()
                os.utime(target, None)
            else:
                os.replace(tmp, target)
            pointer.write_text(target.name, encoding="utf-8")
            replacements[name] = target.name
        except Exception:
            if cached and cached.is_file():
                try:
                    if cats.issubset(set(read_categories(cached, MAX_BYTES))):
                        replacements[name] = cached.name
                        continue
                except Exception:
                    pass
            raise
        finally:
            if tmp.exists():
                tmp.unlink()

    if not replacements:
        return config_json

    def remap(val):
        if not isinstance(val, str):
            return val
        if val.startswith("ext:"):
            parts = val.split(":", 2)
            if len(parts) == 3 and parts[1] in replacements:
                return f"ext:{replacements[parts[1]]}:{parts[2]}"
        elif val.startswith("geosite:") and "geosite.dat" in replacements:
            return f"ext:{replacements['geosite.dat']}:{val[8:]}"
        elif val.startswith("geoip:") and "geoip.dat" in replacements:
            return f"ext:{replacements['geoip.dat']}:{val[6:]}"
        return val

    routing = root.get("routing")
    if isinstance(routing, dict) and isinstance(routing.get("rules"), list):
        for rule in routing["rules"]:
            if not isinstance(rule, dict):
                continue
            for field in ("domain", "ip", "source"):
                if field in rule:
                    v = rule[field]
                    rule[field] = [remap(x) for x in v] if isinstance(v, list) else remap(v)

    return json.dumps(root)
