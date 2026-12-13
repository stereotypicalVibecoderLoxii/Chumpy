"""Material 3 Expressive color scheme generator and wallpaper Monet palette extractor."""

from __future__ import annotations

import colorsys
from pathlib import Path

from PIL import Image

from chumpy_linux.core.models import Accent, ThemeMode, UiSettings

# Baseline Material 3 light/dark schemes matching Jetpack Compose material3 defaults.
_BASE_LIGHT = {
    "primary": "#6750A4",
    "onPrimary": "#FFFFFF",
    "primaryContainer": "#EADDFF",
    "onPrimaryContainer": "#21005D",
    "inversePrimary": "#D0BCFF",
    "secondary": "#625B71",
    "onSecondary": "#FFFFFF",
    "secondaryContainer": "#E8DEF8",
    "onSecondaryContainer": "#1D192B",
    "tertiary": "#7D5260",
    "onTertiary": "#FFFFFF",
    "tertiaryContainer": "#FFD8E4",
    "onTertiaryContainer": "#31111D",
    "background": "#FEF7FF",
    "onBackground": "#1D1B20",
    "surface": "#FEF7FF",
    "onSurface": "#1D1B20",
    "surfaceVariant": "#E7E0EC",
    "onSurfaceVariant": "#49454F",
    "inverseSurface": "#322F35",
    "inverseOnSurface": "#F5EFF7",
    "outline": "#79747E",
    "outlineVariant": "#CAC4D0",
    "surfaceBright": "#FEF7FF",
    "surfaceDim": "#DED8E1",
    "surfaceContainer": "#F3EDF7",
    "surfaceContainerHigh": "#ECE6F0",
    "surfaceContainerHighest": "#E6E0E9",
    "surfaceContainerLow": "#F7F2FA",
    "surfaceContainerLowest": "#FFFFFF",
    "error": "#B3261E",
    "onError": "#FFFFFF",
    "errorContainer": "#F9DEDC",
    "onErrorContainer": "#410E0B",
}

_BASE_DARK = {
    "primary": "#D0BCFF",
    "onPrimary": "#381E72",
    "primaryContainer": "#4F378B",
    "onPrimaryContainer": "#EADDFF",
    "inversePrimary": "#6750A4",
    "secondary": "#CCC2DC",
    "onSecondary": "#332D41",
    "secondaryContainer": "#4A4458",
    "onSecondaryContainer": "#E8DEF8",
    "tertiary": "#EFB8C8",
    "onTertiary": "#492532",
    "tertiaryContainer": "#633B48",
    "onTertiaryContainer": "#FFD8E4",
    "background": "#141218",
    "onBackground": "#E6E0E9",
    "surface": "#141218",
    "onSurface": "#E6E0E9",
    "surfaceVariant": "#49454F",
    "onSurfaceVariant": "#CAC4D0",
    "inverseSurface": "#E6E0E9",
    "inverseOnSurface": "#322F35",
    "outline": "#938F99",
    "outlineVariant": "#49454F",
    "surfaceBright": "#3B383E",
    "surfaceDim": "#141218",
    "surfaceContainer": "#211F26",
    "surfaceContainerHigh": "#2B2930",
    "surfaceContainerHighest": "#36343B",
    "surfaceContainerLow": "#1D1B20",
    "surfaceContainerLowest": "#0F0D13",
    "error": "#F2B8B5",
    "onError": "#601410",
    "errorContainer": "#8C1D18",
    "onErrorContainer": "#F9DEDC",
}

_EXEMPT_ERROR_KEYS = frozenset({"error", "onError", "errorContainer", "onErrorContainer"})


def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    if len(h) == 8:
        h = h[2:]
    return int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0


def _rgb_to_hex(r: float, g: float, b: float) -> str:
    ri = max(0, min(255, round(r * 255)))
    gi = max(0, min(255, round(g * 255)))
    bi = max(0, min(255, round(b * 255)))
    return f"#{ri:02X}{gi:02X}{bi:02X}"


def _rgb_to_hsl(r: float, g: float, b: float) -> tuple[float, float, float]:
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360.0, s, l


def _hsl_to_rgb(hue_deg: float, sat: float, light: float) -> tuple[float, float, float]:
    h = (hue_deg % 360.0) / 360.0
    return colorsys.hls_to_rgb(h, max(0.0, min(1.0, light)), max(0.0, min(1.0, sat)))


def _rehue(hex_color: str, hue_deg: float) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    _, s, l = _rgb_to_hsl(r, g, b)
    if s < 0.02:
        return hex_color
    nr, ng, nb = _hsl_to_rgb(hue_deg, s, l)
    return _rgb_to_hex(nr, ng, nb)


def _desaturate(hex_color: str) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    _, _, l = _rgb_to_hsl(r, g, b)
    nr, ng, nb = _hsl_to_rgb(0.0, 0.0, l)
    return _rgb_to_hex(nr, ng, nb)


def _lerp_hex(c1: str, c2: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return _rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def _rel_luminance(hex_color: str) -> float:
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(c1: str, c2: str) -> float:
    l1 = _rel_luminance(c1)
    l2 = _rel_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def extract_wallpaper_hues(image_path: Path | None) -> list[float]:
    """Extract up to 3 well-separated dominant hue seeds from a wallpaper (WallpaperPalette.kt)."""
    if image_path is None or not image_path.is_file():
        return []
    try:
        with Image.open(image_path) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((192, 192))
            bins = [0.0] * 12
            pixels = rgb.get_flattened_data() if hasattr(rgb, "get_flattened_data") else rgb.getdata()
            for r, g, b in pixels:
                h, s, l = _rgb_to_hsl(r / 255.0, g / 255.0, b / 255.0)
                if s < 0.15 or l < 0.15 or l > 0.85:
                    continue
                idx = min(11, max(0, int(h / 360.0 * 12)))
                bins[idx] += s
            seeds: list[float] = []
            weights = list(bins)
            for _ in range(3):
                best = max(range(12), key=lambda i: weights[i])
                if weights[best] <= 0.0:
                    break
                seeds.append(best * 360.0 / 12.0)
                for n in range(best - 1, best + 2):
                    if 0 <= n < 12:
                        weights[n] = 0.0
            return seeds
    except Exception:
        return []


def build_color_scheme(
    settings: UiSettings,
    system_dark: bool,
    wallpaper_hues: list[float],
    rainbow_hue: float = 0.0,
    system_accent_hue: float | None = None,
    force_dark: bool | None = None,
) -> dict[str, str]:
    """Generate a complete Material 3 Expressive color dictionary."""
    if force_dark is not None:
        dark = force_dark
    elif settings.theme_mode == ThemeMode.SYSTEM:
        dark = system_dark
    elif settings.theme_mode == ThemeMode.LIGHT:
        dark = False
    else:
        dark = True

    base = dict(_BASE_DARK if dark else _BASE_LIGHT)
    acc = settings.accent

    if acc == Accent.MONO:
        scheme = {
            k: (v if k in _EXEMPT_ERROR_KEYS else _desaturate(v))
            for k, v in base.items()
        }
        opposite_bg = _BASE_LIGHT["background"] if dark else _BASE_DARK["background"]
        scheme["primary"] = opposite_bg
        scheme["onPrimary"] = scheme["background"]
        scheme["primaryContainer"] = "#E6E1E9" if dark else "#49454F"
        scheme["onPrimaryContainer"] = "#1D1B20" if dark else "#FFFFFF"
    elif acc == Accent.CUSTOM:
        seed_rgb = (
            ((settings.custom_accent >> 16) & 0xFF) / 255.0,
            ((settings.custom_accent >> 8) & 0xFF) / 255.0,
            (settings.custom_accent & 0xFF) / 255.0,
        )
        sh, ss, sl = _rgb_to_hsl(*seed_rgb)
        scheme = {}
        for k, v in base.items():
            if k in _EXEMPT_ERROR_KEYS:
                scheme[k] = v
                continue
            r, g, b = _hex_to_rgb(v)
            _, s, l = _rgb_to_hsl(r, g, b)
            if s >= 0.02:
                ns = max(0.0, min(1.0, s * ss / 0.62))
                nl = max(0.0, min(1.0, l + (sl - 0.5) * 0.12)) if 0.2 <= l <= 0.8 else l
                nr, ng, nb = _hsl_to_rgb(sh, ns, nl)
                scheme[k] = _rgb_to_hex(nr, ng, nb)
            else:
                scheme[k] = v

        def readable(fg: str, bg: str) -> str:
            if _contrast(fg, bg) >= 4.5:
                return fg
            return "#000000" if _contrast("#000000", bg) >= _contrast("#FFFFFF", bg) else "#FFFFFF"

        def ensure_accent(c: str) -> str:
            r, g, b = _hex_to_rgb(c)
            ch, cs, cl = _rgb_to_hsl(r, g, b)
            cand = c
            step = 0.02 if dark else -0.02
            for _ in range(50):
                if _contrast(cand, scheme["surface"]) >= 3.0:
                    return cand
                cl = max(0.0, min(1.0, cl + step))
                cand = _rgb_to_hex(*_hsl_to_rgb(ch, cs, cl))
            return cand

        scheme["primary"] = ensure_accent(scheme["primary"])
        scheme["secondary"] = ensure_accent(scheme["secondary"])
        scheme["tertiary"] = ensure_accent(scheme["tertiary"])
        scheme["onPrimary"] = readable(scheme["onPrimary"], scheme["primary"])
        scheme["onSecondary"] = readable(scheme["onSecondary"], scheme["secondary"])
        scheme["onTertiary"] = readable(scheme["onTertiary"], scheme["tertiary"])
        scheme["onPrimaryContainer"] = readable(scheme["onPrimaryContainer"], scheme["primaryContainer"])
        scheme["onSecondaryContainer"] = readable(scheme["onSecondaryContainer"], scheme["secondaryContainer"])
        scheme["onTertiaryContainer"] = readable(scheme["onTertiaryContainer"], scheme["tertiaryContainer"])
        scheme["onSurface"] = readable(scheme["onSurface"], scheme["surface"])
        scheme["onSurfaceVariant"] = readable(scheme["onSurfaceVariant"], scheme["surfaceVariant"])
    else:
        if acc == Accent.RAINBOW:
            hue = rainbow_hue
        elif acc == Accent.ADAPTIVE:
            hue = system_accent_hue if system_accent_hue is not None else Accent.SKY.hue
        elif acc.from_wallpaper:
            idx = acc.seed_index
            hue = wallpaper_hues[idx] if 0 <= idx < len(wallpaper_hues) else Accent.SKY.hue
        else:
            hue = acc.hue
        scheme = {
            k: (v if k in _EXEMPT_ERROR_KEYS else _rehue(v, hue))
            for k, v in base.items()
        }

    if dark and settings.theme_mode == ThemeMode.AMOLED and force_dark is None:
        scheme["background"] = "#000000"
        scheme["surface"] = "#000000"
        scheme["surfaceDim"] = "#000000"
        scheme["surfaceContainerLowest"] = "#000000"
        for k in (
            "surfaceContainerLow",
            "surfaceContainer",
            "surfaceContainerHigh",
            "surfaceContainerHighest",
            "surfaceBright",
        ):
            scheme[k] = _lerp_hex(scheme[k], "#000000", 0.5)
        scheme["surfaceVariant"] = _lerp_hex(scheme["surfaceVariant"], "#000000", 0.3)

    return scheme
