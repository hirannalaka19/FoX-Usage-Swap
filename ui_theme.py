"""Colors, fonts, DPI helpers and Windows title-bar styling for FoX CSwap Usage."""

from __future__ import annotations

import ctypes
import tkinter as tk
import tkinter.font as tkfont
import zlib
from dataclasses import dataclass

APP_NAME = "FoX CSwap Usage"

BG = "#0b0d11"
SURFACE = "#14171d"
SURFACE_2 = "#1b1f27"
SURFACE_3 = "#232834"
EDGE = "#222630"
ACTIVE_EDGE = "#f26b1d"
TRACK = "#252a35"
TEXT = "#eef0f4"
MUTED = "#9aa0b0"
FAINT = "#646b7d"
BRAND = "#f26b1d"
BRAND_SOFT = "#2e1d12"
BRAND_HOVER = "#3d2616"
BLUE = "#8ea2ff"
BLUE_SOFT = "#1c2340"
BLUE_HOVER = "#26305a"
GREEN = "#34d399"
GREEN_SOFT = "#112c23"
AMBER = "#fbbf24"
AMBER_SOFT = "#33290f"
RED = "#f87171"
RED_SOFT = "#361b1f"
RED_HOVER = "#4a2228"
VIOLET = "#c084fc"
VIOLET_SOFT = "#291d3a"

CYAN = "#22d3ee"
CYAN_SOFT = "#0f2a31"
GOLD = "#f5c451"
GOLD_SOFT = "#33290f"
PLAN_COLORS = {
    "pro": (BLUE, BLUE_SOFT),
    "max": (GOLD, GOLD_SOFT),
    "team": (GREEN, GREEN_SOFT),
    "enterprise": (CYAN, CYAN_SOFT),
    "free": (MUTED, SURFACE_3),
    "other": (MUTED, SURFACE_3),
}

AVATAR_COLORS = ("#f26b1d", "#8ea2ff", "#34d399", "#c084fc", "#f472b6", "#22d3ee", "#fbbf24")

WARN_PCT = 70.0
CRIT_PCT = 90.0


def usage_color(pct: float, base: str = GREEN) -> str:
    if pct >= CRIT_PCT:
        return RED
    if pct >= WARN_PCT:
        return AMBER
    return base


def avatar_color(key: str) -> str:
    return AVATAR_COLORS[zlib.crc32(key.lower().encode("utf-8")) % len(AVATAR_COLORS)]


def initials(name: str) -> str:
    parts = [p for p in name.replace("_", " ").replace("-", " ").replace(".", " ").split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    word = parts[0] if parts else "?"
    return word[:2].upper()


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def set_app_id() -> None:
    """Own taskbar group + icon instead of Python's."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FoX.CSwapUsage")
    except (AttributeError, OSError):
        pass


def style_titlebar(root: tk.Tk) -> None:
    """Dark caption matching the window background on Windows 11."""
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)
        r, g, b = int(BG[1:3], 16), int(BG[3:5], 16), int(BG[5:7], 16)
        caption = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)
        round_corners = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_corners), 4)
    except (AttributeError, OSError):
        pass


@dataclass(frozen=True)
class Fonts:
    title: tkfont.Font
    name: tkfont.Font
    body: tkfont.Font
    small: tkfont.Font
    tiny: tkfont.Font
    strong: tkfont.Font
    gauge: tkfont.Font
    avatar: tkfont.Font
    mono: tkfont.Font
    icon: tkfont.Font
    icon_small: tkfont.Font


def _pick(families: set[str], *options: str) -> str:
    return next((f for f in options if f in families), "TkDefaultFont")


def load_fonts(root: tk.Tk) -> Fonts:
    fams = set(tkfont.families(root))
    text = _pick(fams, "Segoe UI Variable Text", "Segoe UI")
    semi = _pick(fams, "Segoe UI Semibold", "Segoe UI")
    mono = _pick(fams, "Cascadia Mono", "Consolas", "Courier New")
    icon = _pick(fams, "Segoe Fluent Icons", "Segoe MDL2 Assets")
    return Fonts(
        title=tkfont.Font(root, family=semi, size=12),
        name=tkfont.Font(root, family=semi, size=11),
        body=tkfont.Font(root, family=text, size=9),
        small=tkfont.Font(root, family=text, size=8),
        tiny=tkfont.Font(root, family=semi, size=7),
        strong=tkfont.Font(root, family=semi, size=9),
        gauge=tkfont.Font(root, family=semi, size=12),
        avatar=tkfont.Font(root, family=semi, size=10),
        mono=tkfont.Font(root, family=mono, size=9),
        icon=tkfont.Font(root, family=icon, size=10),
        icon_small=tkfont.Font(root, family=icon, size=8),
    )


def ellipsize(font: tkfont.Font, text: str, max_width: float) -> str:
    if font.measure(text) <= max_width:
        return text
    while text and font.measure(text + "…") > max_width:
        text = text[:-1]
    return text + "…"
