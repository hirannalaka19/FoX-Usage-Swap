"""Colors (dark and light), fonts, sizing and Windows title-bar styling.

Colors are read as attributes of this module (`t.BG`, `t.TEXT`, ...). They are
looked up in the current palette at the moment of use, so switching theme only
needs a redraw. Never copy a color into a default argument or a class
attribute: that would freeze the palette that was active at import time.
"""

from __future__ import annotations

import ctypes
import tkinter as tk
import tkinter.font as tkfont
import zlib
from dataclasses import dataclass

from resources import resource_path

APP_NAME = "FoX Usage Swap"

DARK = {
    "BG": "#0a0b0d", "SURFACE": "#131518", "SURFACE_2": "#1a1d21", "SURFACE_3": "#24282e",
    "EDGE": "#23272d", "ACTIVE_EDGE": "#f26b1d", "TRACK": "#252a31",
    "TEXT": "#f1f3f6", "MUTED": "#a5adba", "FAINT": "#6e7888",
    "BRAND": "#f58a3c", "BRAND_SOFT": "#2f1d10", "BRAND_HOVER": "#412814",
    "BLUE": "#93a5ff", "BLUE_SOFT": "#181f38", "BLUE_HOVER": "#222c50",
    "GREEN": "#5ee6c0", "GREEN_SOFT": "#0f2b27",
    "AMBER": "#fbbf24", "AMBER_SOFT": "#2e250f",
    "RED": "#f87171", "RED_SOFT": "#30181c", "RED_HOVER": "#442127",
    "VIOLET": "#b9b6f7", "VIOLET_SOFT": "#211f3a",
    "CYAN": "#3fd5f0", "CYAN_SOFT": "#0d2830",
    "GOLD": "#f5c451", "GOLD_SOFT": "#2d250f",
    "PINK": "#f0457a", "PINK_SOFT": "#301320",
    "GEMINI_BLUE": "#7cacf8", "GEMINI_BLUE_SOFT": "#14233d",
    "GEMINI_VIOLET": "#c69af5", "GEMINI_VIOLET_SOFT": "#2a1b3d",
    "SIDEBAR": "#0f1113", "SIDEBAR_HI": "#1d2126",
    "HI_BG": "#f6f7f9", "HI_TEXT": "#1b222b", "HI_MUTED": "#7a8594", "HI_TRACK": "#e3e7ec",
    "BRAND_SOLID": "#d65a12", "BRAND_SOLID_HOVER": "#ee6a1c",
    "DANGER_SOLID": "#b4373f", "DANGER_SOLID_HOVER": "#cc434b",
    "WARN_SOLID": "#8a6412", "WARN_SOLID_HOVER": "#a3770f",
    "ON_SOLID": "#ffffff", "AVATAR_TEXT": "#0a0b0d",
}

LIGHT = {
    "BG": "#f2f3f6", "SURFACE": "#ffffff", "SURFACE_2": "#e9ecf1", "SURFACE_3": "#dce0e8",
    "EDGE": "#d5dae3", "ACTIVE_EDGE": "#e8590c", "TRACK": "#e1e5ec",
    "TEXT": "#151920", "MUTED": "#525c70", "FAINT": "#7f899c",
    "BRAND": "#d4510a", "BRAND_SOFT": "#fde7d8", "BRAND_HOVER": "#fad3b8",
    "BLUE": "#3550d4", "BLUE_SOFT": "#e2e7fd", "BLUE_HOVER": "#cbd4fb",
    "GREEN": "#0c8f61", "GREEN_SOFT": "#d8f4e8",
    "AMBER": "#a86a0c", "AMBER_SOFT": "#fcefcf",
    "RED": "#d03434", "RED_SOFT": "#fde2e2", "RED_HOVER": "#fac8c8",
    "VIOLET": "#7d4fd6", "VIOLET_SOFT": "#ece4fd",
    "CYAN": "#0b7f96", "CYAN_SOFT": "#d6f2f7",
    "GOLD": "#9a6d06", "GOLD_SOFT": "#faeecb",
    "PINK": "#d4275f", "PINK_SOFT": "#fde0ea",
    "GEMINI_BLUE": "#1b66d2", "GEMINI_BLUE_SOFT": "#dde9fc",
    "GEMINI_VIOLET": "#8a3fc9", "GEMINI_VIOLET_SOFT": "#f1e4fb",
    "SIDEBAR": "#e2e7ee", "SIDEBAR_HI": "#cfd8e3",
    "HI_BG": "#202731", "HI_TEXT": "#f1f3f6", "HI_MUTED": "#a5adba", "HI_TRACK": "#343e4b",
    "BRAND_SOLID": "#e8590c", "BRAND_SOLID_HOVER": "#cf4d07",
    "DANGER_SOLID": "#d03434", "DANGER_SOLID_HOVER": "#b92b2b",
    "WARN_SOLID": "#c4860f", "WARN_SOLID_HOVER": "#ad750a",
    "ON_SOLID": "#ffffff", "AVATAR_TEXT": "#ffffff",
}

PALETTES = {"dark": DARK, "light": LIGHT}
_active = {"name": "dark"}

AVATAR_COLORS = ("#f58a3c", "#7f95ff", "#3fd6ae", "#b48cf5", "#f06ba8", "#35c6e0", "#eab63a")
PLAN_TOKENS = {
    "pro": ("BLUE", "BLUE_SOFT"), "max": ("GOLD", "GOLD_SOFT"), "ultra": ("VIOLET", "VIOLET_SOFT"),
    "lapsed": ("RED", "RED_SOFT"), "team": ("GREEN", "GREEN_SOFT"),
    "enterprise": ("CYAN", "CYAN_SOFT"), "free": ("MUTED", "SURFACE_3"), "other": ("MUTED", "SURFACE_3"),
    # Gemini plans (Google AI): Pro in Gemini blue, Ultra in Gemini violet
    "gemini_free": ("MUTED", "SURFACE_3"), "gemini_pro": ("GEMINI_BLUE", "GEMINI_BLUE_SOFT"),
    "gemini_ultra": ("GEMINI_VIOLET", "GEMINI_VIOLET_SOFT"), "gemini_other": ("MUTED", "SURFACE_3"),
}
# The Gemini sparkle is filled with Gemini's gradient: blue, violet, rose.
GEMINI_GRADIENTS = {
    "gemini_pro": ("#4796e3", "#9177c7"), "gemini_ultra": ("#9177c7", "#ca6673"),
    "gemini": ("#4796e3", "#9177c7", "#ca6673"),
}

WARN_PCT = 70.0
CRIT_PCT = 90.0
FONT_FILES = ("Poppins-Regular.ttf", "Poppins-Medium.ttf", "Poppins-SemiBold.ttf")
FR_PRIVATE = 0x10
_fonts_loaded = {"done": False}


def __getattr__(name: str) -> str:
    """Resolve color tokens (t.BG ...) against the current palette."""
    try:
        return PALETTES[_active["name"]][name]
    except KeyError:
        raise AttributeError(f"module 'ui_theme' has no attribute {name!r}") from None


def color(token: str) -> str:
    return PALETTES[_active["name"]][token]


def mix(a: str, b: str, amount: float) -> str:
    """Blend color `a` toward `b` by amount (0..1)."""
    pa, pb = (int(a[i:i + 2], 16) for i in (1, 3, 5)), (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(pa, pb))


def theme_name() -> str:
    return _active["name"]


def system_theme() -> str:
    """'light' or 'dark' from the Windows 'app mode' setting (dark if unknown)."""
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if value else "dark"
    except (OSError, ImportError):
        return "dark"


def resolve_theme(setting: str) -> str:
    if setting in PALETTES:
        return setting
    return system_theme()


def set_theme(setting: str) -> str:
    """Activate 'dark', 'light' or 'system'. Returns the palette now in use."""
    _active["name"] = resolve_theme(setting)
    return _active["name"]


def plan_colors(kind: str) -> tuple[str, str]:
    fg, bg = PLAN_TOKENS.get(kind, PLAN_TOKENS["other"])
    return color(fg), color(bg)


def usage_color(pct: float, base: str | None = None) -> str:
    if pct >= CRIT_PCT:
        return color("RED")
    if pct >= WARN_PCT:
        return color("AMBER")
    return base or color("GREEN")


def usage_status(pct: float | None) -> str:
    """'ok' | 'warn' | 'bad' | 'idle' for a usage figure (tray, taskbar, bubble)."""
    if pct is None:
        return "idle"
    return "bad" if pct >= CRIT_PCT else "warn" if pct >= WARN_PCT else "ok"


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
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FoX.UsageSwap")
    except (AttributeError, OSError):
        pass


def style_titlebar(window: tk.Misc, token: str = "BG") -> None:
    """Caption colored like the window background (Windows 11); follows the theme."""
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1 if theme_name() == "dark" else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)
        bg = color(token)
        r, g, b = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
        caption = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)
        round_corners = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_corners), 4)
    except (AttributeError, OSError):
        pass


def load_private_fonts() -> bool:
    """Make the bundled Poppins fonts usable by this process only (no system install)."""
    if _fonts_loaded["done"]:
        return True
    added = 0
    try:
        for name in FONT_FILES:
            path = resource_path("fonts") / name
            if path.exists():
                added += ctypes.windll.gdi32.AddFontResourceExW(str(path), FR_PRIVATE, 0)
    except (AttributeError, OSError):
        return False
    _fonts_loaded["done"] = added > 0
    return _fonts_loaded["done"]


@dataclass(frozen=True)
class Fonts:
    title: tkfont.Font      # window and card titles
    name: tkfont.Font       # account names
    body: tkfont.Font
    small: tkfont.Font
    tiny: tkfont.Font       # labels in capitals
    strong: tkfont.Font
    gauge: tkfont.Font      # numbers inside rings
    avatar: tkfont.Font
    mono: tkfont.Font
    icon: tkfont.Font
    icon_small: tkfont.Font
    big: tkfont.Font        # page titles
    num: tkfont.Font        # large figures


def _pick(families: set[str], *options: str) -> str:
    return next((f for f in options if f in families), "TkDefaultFont")


def load_fonts(root: tk.Misc, zoom: float = 1.0) -> Fonts:
    """Fonts at `zoom` times the base size (the whole UI scales with them).

    Headings and figures use Poppins when the bundled font files are present;
    small text stays in Windows' own UI font, which is sharper at that size.
    """
    load_private_fonts()
    fams = set(tkfont.families(root))
    text = _pick(fams, "Segoe UI Variable Text", "Segoe UI")
    semi = _pick(fams, "Segoe UI Semibold", "Segoe UI")
    head = _pick(fams, "Poppins Medium", "Segoe UI Semibold", "Segoe UI")
    bold = _pick(fams, "Poppins SemiBold", "Segoe UI Semibold", "Segoe UI")
    mono = _pick(fams, "Cascadia Mono", "Consolas", "Courier New")
    icon = _pick(fams, "Segoe Fluent Icons", "Segoe MDL2 Assets")

    def make(family: str, size: float) -> tkfont.Font:
        return tkfont.Font(root, family=family, size=max(6, round(size * zoom)))

    return Fonts(
        title=make(bold, 12), name=make(head, 11), body=make(text, 9), small=make(text, 8),
        tiny=make(semi, 7), strong=make(semi, 9), gauge=make(head, 12), avatar=make(head, 10),
        mono=make(mono, 9), icon=make(icon, 10), icon_small=make(icon, 8),
        big=make(bold, 16), num=make(head, 20),
    )


def ellipsize(font: tkfont.Font, text: str, max_width: float) -> str:
    if font.measure(text) <= max_width:
        return text
    while text and font.measure(text + "…") > max_width:
        text = text[:-1]
    return text + "…"


def wrap(font: tkfont.Font, text: str, max_width: float, max_lines: int) -> list[str]:
    """`text` broken at spaces into at most `max_lines` lines that fit; what is left over is cut
    with an ellipsis on the last line."""
    words, lines, line = text.split(), [], ""
    for index, word in enumerate(words):
        longer = f"{line} {word}" if line else word
        if not line or font.measure(longer) <= max_width:
            line = longer
        elif len(lines) == max_lines - 1:
            line = " ".join([line, *words[index:]])
            break
        else:
            lines.append(line)
            line = word
    return [ellipsize(font, part, max_width) for part in (*lines, line)]


@dataclass(frozen=True)
class Ui:
    """Everything a widget needs to draw: shapes cache, fonts and pixel scale."""
    shapes: object   # ui_shapes.Shapes (kept loose to avoid an import cycle)
    fonts: Fonts
    s: float         # pixels per layout unit = DPI scale x size setting
