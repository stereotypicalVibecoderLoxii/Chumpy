"""Desktop system proxy configuration for PROXY and MIXED modes."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .storage import atomic_write_text, default_config_dir

_IGNORE_HOSTS = "['localhost', '127.0.0.0/8', '::1', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16']"


def _state_file(config_dir: Path) -> Path:
    return config_dir / "proxy-backup.json"


def _env_file(config_dir: Path) -> Path:
    return config_dir / "proxy.env"


def _run_quiet(cmd: list[str]) -> str | None:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=2.0)
        return res.stdout.strip() if res.returncode == 0 else None
    except Exception:
        return None


def apply_desktop_proxy(socks_port: int, http_port: int, config_dir: Path | None = None) -> None:
    """Configure environment file and GNOME/KDE desktop proxy settings."""
    cdir = config_dir or default_config_dir()
    cdir.mkdir(parents=True, exist_ok=True)

    env_text = (
        f"export HTTP_PROXY=http://127.0.0.1:{http_port}\n"
        f"export HTTPS_PROXY=http://127.0.0.1:{http_port}\n"
        f"export ALL_PROXY=socks5h://127.0.0.1:{socks_port}\n"
        f"export http_proxy=http://127.0.0.1:{http_port}\n"
        f"export https_proxy=http://127.0.0.1:{http_port}\n"
        f"export all_proxy=socks5h://127.0.0.1:{socks_port}\n"
        "export NO_PROXY=localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16\n"
    )
    atomic_write_text(_env_file(cdir), env_text)

    backup: dict = {}
    if shutil.which("gsettings"):
        prev_mode = _run_quiet(["gsettings", "get", "org.gnome.system.proxy", "mode"])
        if prev_mode is not None:
            backup["gnome_mode"] = prev_mode
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy", "mode", "'manual'"])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy.http", "host", "'127.0.0.1'"])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy.http", "port", str(http_port)])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy.https", "host", "'127.0.0.1'"])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy.https", "port", str(http_port)])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy.socks", "host", "'127.0.0.1'"])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy.socks", "port", str(socks_port)])
            _run_quiet(["gsettings", "set", "org.gnome.system.proxy", "ignore-hosts", _IGNORE_HOSTS])

    if shutil.which("kwriteconfig6"):
        kread = shutil.which("kreadconfig6")
        prev_kde = None
        if kread:
            prev_kde = _run_quiet(
                [kread, "--file", "kioslaverc", "--group", "Proxy Settings", "--key", "ProxyType"]
            )
        backup["kde_proxy_type"] = prev_kde if prev_kde is not None else "0"
        _run_quiet(
            ["kwriteconfig6", "--file", "kioslaverc", "--group", "Proxy Settings", "--key", "ProxyType", "1"]
        )
        _run_quiet(
            [
                "kwriteconfig6",
                "--file",
                "kioslaverc",
                "--group",
                "Proxy Settings",
                "--key",
                "httpProxy",
                f"http://127.0.0.1:{http_port}",
            ]
        )
        _run_quiet(
            [
                "kwriteconfig6",
                "--file",
                "kioslaverc",
                "--group",
                "Proxy Settings",
                "--key",
                "httpsProxy",
                f"http://127.0.0.1:{http_port}",
            ]
        )
        _run_quiet(
            [
                "kwriteconfig6",
                "--file",
                "kioslaverc",
                "--group",
                "Proxy Settings",
                "--key",
                "socksProxy",
                f"socks://127.0.0.1:{socks_port}",
            ]
        )

    if backup and not _state_file(cdir).exists():
        atomic_write_text(_state_file(cdir), json.dumps(backup))


def clear_desktop_proxy(config_dir: Path | None = None) -> None:
    """Restore previous GNOME/KDE proxy mode only if Chumpy applied one, and remove proxy.env."""
    cdir = config_dir or default_config_dir()
    _env_file(cdir).unlink(missing_ok=True)
    sf = _state_file(cdir)
    if not sf.is_file():
        return
    backup: dict = {}
    try:
        backup = json.loads(sf.read_text(encoding="utf-8"))
    except Exception:
        backup = {}
    sf.unlink(missing_ok=True)

    if "gnome_mode" in backup and shutil.which("gsettings"):
        prev = backup.get("gnome_mode") or "'none'"
        _run_quiet(["gsettings", "set", "org.gnome.system.proxy", "mode", prev])

    if "kde_proxy_type" in backup and shutil.which("kwriteconfig6"):
        prev_kde = backup.get("kde_proxy_type") or "0"
        _run_quiet(
            [
                "kwriteconfig6",
                "--file",
                "kioslaverc",
                "--group",
                "Proxy Settings",
                "--key",
                "ProxyType",
                str(prev_kde),
            ]
        )
