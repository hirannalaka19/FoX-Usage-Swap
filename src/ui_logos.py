"""Account avatars: a Claude spark or the Gemini sparkle, so the kind of account is clear at a glance.

Both marks are drawn here (supersampled with Pillow) and cached per size and
colour, like the other shapes. The Claude spark is a burst of rounded rays in
Claude's orange; the Gemini sparkle is the four-pointed star in Gemini's gradient.
"""

from __future__ import annotations

import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

import ui_theme as t
from ui_plan import sparkle_icon
from ui_shapes import DOWNSCALE, SUPERSAMPLE, clear, put, rgba

CLAUDE_ORANGE = "#d97757"
CLAUDE_RAYS = 11
RAY_LENGTHS = (0.96, 0.74, 0.88, 0.70)     # of the radius, repeating, for an uneven hand-drawn burst
RAY_WIDTH = 0.15                            # of the size
LOGO_SHARE = 0.58                           # the mark's size inside the avatar circle
AVATAR_TINTS = {"claude": "BRAND_SOFT", "gemini": "GEMINI_BLUE_SOFT"}


def render_claude_mark(size: int, color: str = CLAUDE_ORANGE) -> Image.Image:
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


def claude_mark(shapes, size: float, color: str = CLAUDE_ORANGE) -> ImageTk.PhotoImage:
    size = max(6, round(size))
    key = ("claude_mark", size, color)
    cached = shapes._get(key)
    if cached is not None:
        return cached
    return shapes._store(key, render_claude_mark(size, color))


def draw_avatar(canvas: tk.Canvas, ui: t.Ui, x: float, y: float, diameter: float, kind: str,
                tags: tuple[str, ...] = ()) -> None:
    """A tinted circle with the account kind's mark ("claude" or "gemini"), top-left at (x, y)."""
    put(canvas, x, y, ui.shapes.circle(diameter, t.color(AVATAR_TINTS.get(kind, "SURFACE_3"))), tags=tags)
    logo = diameter * LOGO_SHARE
    image = (sparkle_icon(ui.shapes, logo, t.GEMINI_GRADIENTS["gemini"]) if kind == "gemini"
             else claude_mark(ui.shapes, logo))
    put(canvas, x + (diameter - logo) / 2, y + (diameter - logo) / 2, image, tags=tags)
