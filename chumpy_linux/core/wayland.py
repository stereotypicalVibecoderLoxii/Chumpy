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
