"""Discover installed desktop applications and running user processes for split tunneling."""

from __future__ import annotations

import os
import re
import shlex
import shutil
from pathlib import Path

_WRAPPER_BINS = frozenset(
    {
        "env",
        "sh",
        "bash",
        "zsh",
        "dash",
        "fish",
        "python",
        "python3",
        "flatpak",
        "gtk-launch",
        "xdg-open",
        "nohup",
        "setsid",
        "sudo",
        "pkexec",
        "prime-run",
        "gamemoderun",
        "mangohud",
    }
)
_RUNTIME_RE = re.compile(r"^(python\d*(\.\d+)*|electron\d*|node\d*|java\d*|wine\d*|bwrap|lua\d*)$", re.I)
_FLAGS_WITH_ARG = frozenset({"-u", "-C", "--branch", "--arch", "--command", "--filesystem", "--share", "--unshare"})


def _is_wrapper_or_runtime(name: str) -> bool:
    low = name.lower()
    return low in _WRAPPER_BINS or bool(_RUNTIME_RE.match(low))


def _extract_exec_candidates(exec_line: str) -> tuple[str, list[str]]:
    """Extract primary process name and non-runtime resolved aliases from a .desktop Exec= value."""
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        tokens = exec_line.split()

    cmd_token = ""
    skip_next = False
    in_flatpak = False
    for idx, tok in enumerate(tokens):
        if skip_next:
            skip_next = False
            continue
        base = os.path.basename(tok)
        if tok.startswith("%"):
            continue
        if "=" in tok and not tok.startswith(("/", "./")):
            continue
        if tok.startswith("-"):
            if tok in _FLAGS_WITH_ARG:
                skip_next = True
            elif tok in ("-c", "-lc") and idx + 1 < len(tokens):
                # Unwrap inner shell command string (e.g. sh -c "discord --flag").
                return _extract_exec_candidates(tokens[idx + 1])
            continue
        if base == "flatpak":
            in_flatpak = True
            continue
        if in_flatpak and base == "run":
            continue
        if _is_wrapper_or_runtime(base):
            continue
        cmd_token = tok
        break

    if not cmd_token:
        return "", []

    primary = os.path.basename(cmd_token)
    aliases: list[str] = [primary]
    resolved_target = shutil.which(cmd_token) if "/" not in cmd_token else cmd_token
    if resolved_target:
        try:
            real_name = Path(resolved_target).resolve().name
            if real_name and not _is_wrapper_or_runtime(real_name) and real_name not in aliases:
                aliases.append(real_name)
        except OSError:
            pass
    return primary, aliases


def _running_user_processes() -> dict[str, str]:
    """Return mapping of lowercased executable/process name -> canonical name for current UID."""
    uid = os.getuid()
    found: dict[str, str] = {}
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return found
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            cand = ""
            try:
                raw_exe = os.readlink(entry / "exe")
                if raw_exe.endswith(" (deleted)"):
                    raw_exe = raw_exe[:-10]
                cand = Path(raw_exe).name
            except OSError:
                cand = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
            if cand and not _is_wrapper_or_runtime(cand):
                found.setdefault(cand.lower(), cand)
        except OSError:
            continue
    return found


def _desktop_entries(dirs: list[Path]) -> list[tuple[str, str, str, list[str]]]:
    """Parse non-hidden .desktop entries returning (name, name_ru, primary_proc, aliases)."""
    entries: list[tuple[str, str, str, list[str]]] = []
    seen_procs: set[str] = set()
    for d in dirs:
        if not d.is_dir():
            continue
        for file_path in sorted(d.glob("*.desktop")):
            try:
                text = file_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            in_main = False
            no_display = False
            hidden = False
            name = ""
            name_ru = ""
            exec_line = ""
            for raw_line in text.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    in_main = line == "[Desktop Entry]"
                    continue
                if not in_main or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k == "NoDisplay" and v.lower() == "true":
                    no_display = True
                elif k == "Hidden" and v.lower() == "true":
                    hidden = True
                elif k == "Name" and not name:
                    name = v
                elif k == "Name[ru]" and not name_ru:
                    name_ru = v
                elif k == "Exec" and not exec_line:
                    exec_line = v
            if no_display or hidden or not exec_line:
                continue
            primary, aliases = _extract_exec_candidates(exec_line)
            if not primary or primary.lower() in seen_procs:
                continue
            seen_procs.add(primary.lower())
            entries.append((name or primary, name_ru, primary, aliases))
    return entries


def discover_apps(
    direct_apps: tuple[str, ...] = (),
    zapret_apps: tuple[str, ...] = (),
    *,
    desktop_dirs: list[Path] | None = None,
    lang: str = "ru",
) -> list[dict]:
    """Build merged list of installed apps, running processes, and configured split-tunnel entries."""
    dirs = (
        [
            Path.home() / ".local" / "share" / "applications",
            Path("/usr/share/applications"),
        ]
        if desktop_dirs is None
        else desktop_dirs
    )
    running = _running_user_processes()
    direct_low = {a.lower() for a in direct_apps}
    zapret_low = {a.lower() for a in zapret_apps}

    rows: list[dict] = []
    known_tokens: set[str] = set()

    for name, name_ru, primary, aliases in _desktop_entries(dirs):
        display_title = (name_ru or name) if lang == "ru" else name
        low_aliases = [a.lower() for a in aliases]
        is_running = any(la in running for la in low_aliases)
        bypass_vpn = any(la in direct_low or la in zapret_low for la in low_aliases)
        use_zapret = any(la in zapret_low for la in low_aliases)
        known_tokens.update(low_aliases)
        rows.append(
            {
                "id": primary,
                "title": display_title,
                "process": primary,
                "aliases": aliases,
                "running": is_running,
                "bypassVpn": bypass_vpn,
                "useZapret": use_zapret,
            }
        )

    # Append manually configured or currently running processes not matched by .desktop files.
    for token in (*direct_apps, *zapret_apps):
        if token.lower() in known_tokens:
            continue
        known_tokens.add(token.lower())
        rows.append(
            {
                "id": token,
                "title": token,
                "process": token,
                "aliases": [token],
                "running": token.lower() in running,
                "bypassVpn": True,
                "useZapret": token.lower() in zapret_low,
            }
        )

    for low_name, proc_name in sorted(running.items()):
        if low_name in known_tokens:
            continue
        known_tokens.add(low_name)
        rows.append(
            {
                "id": proc_name,
                "title": proc_name,
                "process": proc_name,
                "aliases": [proc_name],
                "running": True,
                "bypassVpn": False,
                "useZapret": False,
            }
        )

    rows.sort(key=lambda r: (not r["bypassVpn"], not r["running"], r["title"].lower()))
    return rows
