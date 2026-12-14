"""Wayland, Hyprland, clipboard, notification, and QR code utilities."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import qrcode


def runtime_socket_dir() -> Path:
    xdg = os.environ.get("XDG_RUNTIME_DIR", "")
    if xdg:
        return Path(xdg)
    fallback = Path(f"/tmp/chumpy-runtime-{os.getuid()}")
    fallback.mkdir(parents=True, exist_ok=True)
    os.chmod(fallback, 0o700)
    return fallback


def gui_ipc_socket_path() -> Path:
    return runtime_socket_dir() / "chumpy-gui.sock"


def copy_to_clipboard(text: str) -> bool:
    """Copy text using wl-copy (Wayland) if available, fallback to Qt clipboard in GUI."""
    if shutil.which("wl-copy"):
        try:
            subprocess.run(["wl-copy"], input=text.encode("utf-8"), timeout=2.0, check=True)
            return True
        except Exception:
            pass
    return False


def read_clipboard() -> str:
    if shutil.which("wl-paste"):
        try:
            res = subprocess.run(
                ["wl-paste", "--no-newline"], capture_output=True, timeout=2.0
            )
            if res.returncode == 0:
                return res.stdout.decode("utf-8", errors="replace")
        except Exception:
            pass
    return ""


def send_notification(title: str, body: str, urgency: str = "normal") -> None:
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(
                [
                    "notify-send",
                    "-a",
                    "Chumpy",
                    "-u",
                    urgency,
                    title,
                    body,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


def decode_qr_from_image(image_path: Path) -> str | None:
    """Decode first QR code payload from an image file using zbarimg."""
    if not image_path.is_file() or not shutil.which("zbarimg"):
        return None
    try:
        res = subprocess.run(
            ["zbarimg", "--quiet", "--raw", str(image_path)],
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        if res.returncode == 0:
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            return lines[0] if lines else None
    except Exception:
        pass
    return None


def scan_qr_from_screen() -> str | None:
    """Capture Wayland screen (or slurp region if installed) via grim and decode QR."""
    if not shutil.which("grim") or not shutil.which("zbarimg"):
        return None
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        shot = Path(tf.name)
    try:
        cmd = ["grim", str(shot)]
        if shutil.which("slurp"):
            sel = subprocess.run(["slurp"], capture_output=True, text=True, timeout=30.0)
            if sel.returncode == 0 and sel.stdout.strip():
                cmd = ["grim", "-g", sel.stdout.strip(), str(shot)]
            elif sel.returncode != 0:
                # User cancelled slurp; fallback or return None.
                return None
        res = subprocess.run(cmd, capture_output=True, timeout=5.0)
        if res.returncode != 0:
            return None
        return decode_qr_from_image(shot)
    except Exception:
        return None
    finally:
        shot.unlink(missing_ok=True)


def generate_qr_png(payload: str, out_path: Path) -> Path:
    img = qrcode.make(payload)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path))
    return out_path


def autostart_desktop_path(config_dir: Path | None = None) -> Path:
    base = config_dir or Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "autostart"
    return base / "dev.chumpy.Client.desktop"


def is_autostart_enabled(config_dir: Path | None = None) -> bool:
    return autostart_desktop_path(config_dir).is_file()


def set_autostart_enabled(
    enabled: bool,
    *,
    minimized: bool = True,
    root_dir: Path | None = None,
    config_dir: Path | None = None,
) -> bool:
    """Create or remove XDG autostart desktop entry for Chumpy."""
    path = autostart_desktop_path(config_dir)
    if not enabled:
        path.unlink(missing_ok=True)
        return False

    repo_root = (root_dir or Path(__file__).resolve().parent.parent.parent).resolve()
    installed_bin = Path.home() / ".local" / "bin" / "chumpy"
    exec_bin = str(installed_bin if installed_bin.exists() else (repo_root / "chumpy"))
    exec_line = f'"{exec_bin}" --minimized' if minimized else f'"{exec_bin}"'
    icon_line = str(repo_root / "assets" / "icon.svg")

    content = "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=Chumpy",
            "GenericName=VPN Client",
            "Comment=Material 3 Expressive Xray client for Linux & Wayland",
            f"Exec={exec_line}",
            f"Icon={icon_line}",
            "Terminal=false",
            "Categories=Network;Security;",
            "StartupWMClass=dev.chumpy.Client",
            "X-GNOME-Autostart-enabled=true",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def detect_zapret_running() -> bool:
    """Return True if a local zapret packet-desync daemon (nfqws/tpws) is running."""
    proc_root = Path("/proc")
    if proc_root.is_dir():
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                continue
            if comm in ("nfqws", "tpws"):
                return True
        return False
    return False
