"""Claude and Gemini logos: account pictures, Gemini plan badges, the summary rows.

The logos are `claude.png` and `gemini.png` in the assets folder (bundled at the
root of the .exe). Each is scaled once per size and cached with the other
shapes. If a file is missing, a drawn stand-in is used instead: a burst of
rounded rays for Claude, the four-pointed sparkle for Gemini. The program
logos ("vscode", "antigravity") come from the installed programs instead
(see program_icons).
"""

from __future__ import annotations

import math
import tkinter as tk
from functools import lru_cache

from PIL import Image, ImageDraw, ImageTk

import program_icons
import ui_theme as t
from resources import resource_path
from ui_shapes import DOWNSCALE, SUPERSAMPLE, clear, put, rgba

LOGO_FILES = {"claude": "claude.png", "gemini": "gemini.png"}
CLAUDE_ORANGE = "#d97757"
CLAUDE_RAYS = 11
RAY_LENGTHS = (0.96, 0.74, 0.88, 0.70)     # of the radius, repeating, for an uneven burst
RAY_WIDTH = 0.15                            # of the size
GEMINI_SHARE = 0.86                         # the Gemini sparkle's size inside an avatar


@lru_cache(maxsize=None)
def logo_source(kind: str) -> Image.Image | None:
    """The full-size logo, or None when its file is missing or unreadable."""
    if kind not in LOGO_FILES:
        return None
    path = resource_path(LOGO_FILES[kind])
    try:
        with Image.open(path) as img:
            return img.convert("RGBA")
    except (OSError, ValueError):
        return None


def render_claude_mark(size: int, color: str = CLAUDE_ORANGE) -> Image.Image:
    """Stand-in for claude.png: a burst of rounded rays."""
    big = size * SUPERSAMPLE
    img = Image.new("RGBA", (big, big), clear(color))
    draw = ImageDraw.Draw(img)
    centre, radius = big / 2, big / 2
    width = max(2, round(RAY_WIDTH * big))
    cap = width / 2
    for i in range(CLAUDE_RAYS):
        angle = 2 * math.pi * i / CLAUDE_RAYS - math.pi / 2
        reach = (radius - cap) * RAY_LENGTHS[i % len(RAY_LENGTHS)]
        end = (centre + reach * math.cos(angle), centre + reach * math.sin(angle))
        draw.line([(centre, centre), end], fill=rgba(color), width=width)
        draw.ellipse((end[0] - cap, end[1] - cap, end[0] + cap, end[1] + cap), fill=rgba(color))
    draw.ellipse((centre - width, centre - width, centre + width, centre + width), fill=rgba(color))
    return img.resize((size, size), DOWNSCALE)


def render_logo(kind: str, size: int) -> Image.Image:
    if kind in program_icons.PROGRAM_NAMES:
        return program_icons.render_program_icon(kind, size)
    source = logo_source(kind)
    if source is not None:
        return source.resize((size, size), Image.LANCZOS)
    if kind == "gemini":
        from ui_plan import render_sparkle          # late import: ui_plan uses this module
        return render_sparkle(size, t.GEMINI_GRADIENTS["gemini"])
    return render_claude_mark(size)


def logo_icon(shapes, kind: str, size: float) -> ImageTk.PhotoImage:
    """The logo as a size x size picture, cached per size."""
    size = max(6, round(size))
    key = ("logo", kind, size)
    cached = shapes._get(key)
    if cached is not None:
        return cached
    return shapes._store(key, render_logo(kind, size))


def draw_logo(canvas: tk.Canvas, ui: t.Ui, x: float, cy: float, kind: str, size: float,
              tags: tuple[str, ...] = ()) -> float:
    """The logo with its left edge at x, centred on cy (size in logical px). Returns its width."""
    width = size * ui.s
    put(canvas, x, cy - width / 2, logo_icon(ui.shapes, kind, width), tags=tags)
    return width


def draw_avatar(canvas: tk.Canvas, ui: t.Ui, x: float, y: float, diameter: float, kind: str,
                tags: tuple[str, ...] = ()) -> None:
    """The account's picture: the Claude app icon, or the Gemini sparkle; top-left at (x, y)."""
    size = diameter if kind == "claude" else diameter * GEMINI_SHARE
    offset = (diameter - size) / 2
    put(canvas, x + offset, y + offset, logo_icon(ui.shapes, kind, size), tags=tags)
