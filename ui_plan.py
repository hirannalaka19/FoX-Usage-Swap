"""Plan badges: every subscription kind has its own icon.

    free        person         pro          lightning bolt
    max         flame          ultra        gem
    team        people         enterprise   building
    lapsed      crossed circle other        circle

The icons are the same outline style as the rest of the interface (Windows'
icon font). That font has no gem, so the Ultra gem is drawn here as an outline
of the same weight.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

import ui_icons as icons
import ui_theme as t
from cswap_data import Plan
from ui_shapes import DOWNSCALE, SUPERSAMPLE, Shapes, clear, put, rgba

PLAN_GLYPHS = {
    "free": icons.PERSON, "pro": icons.BOLT, "max": icons.FLAME, "team": icons.PEOPLE,
    "enterprise": icons.BUILDING, "lapsed": icons.MINUS_CIRCLE, "other": icons.CIRCLE,
}
GEM_KIND = "ultra"
# The gem on a 0..1 square (y grows downward): outline, girdle and two facets.
GEM_LINES = (
    ((0.50, 0.93), (0.05, 0.38), (0.26, 0.09), (0.74, 0.09), (0.95, 0.38), (0.50, 0.93)),
    ((0.05, 0.38), (0.95, 0.38)),
    ((0.34, 0.38), (0.50, 0.93), (0.66, 0.38)),
)
GEM_STROKE = 0.085
ICON_SIZE = 11          # logical px inside a badge
BADGE_PAD = 6
ICON_GAP = 4


def plan_glyph(kind: str) -> str | None:
    """The icon-font character for a plan kind; None for the drawn gem."""
    if kind == GEM_KIND:
        return None
    return PLAN_GLYPHS.get(kind, PLAN_GLYPHS["other"])


def render_gem(size: int, color: str) -> Image.Image:
    big = size * SUPERSAMPLE
    img = Image.new("RGBA", (big, big), clear(color))
    draw = ImageDraw.Draw(img)
    width = max(1, round(GEM_STROKE * big))
    for points in GEM_LINES:
        draw.line([(x * big, y * big) for x, y in points], fill=rgba(color), width=width, joint="curve")
    return img.resize((size, size), DOWNSCALE)


def gem_icon(shapes: Shapes, size: float, color: str) -> ImageTk.PhotoImage:
    size = max(6, round(size))
    key = ("gem", size, color)
    cached = shapes._get(key)
    if cached is not None:
        return cached
    return shapes._store(key, render_gem(size, color))


def draw_plan_icon(canvas: tk.Canvas, ui: t.Ui, x: float, cy: float, kind: str, color: str,
                   size: float = ICON_SIZE) -> float:
    """The plan's icon with its left edge at x, centred on cy. Returns the width it took."""
    s = ui.s
    width = size * s
    glyph = plan_glyph(kind)
    if glyph is None:
        put(canvas, x, cy - width / 2, gem_icon(ui.shapes, width, color))
    else:
        canvas.create_text(x + width / 2, cy, text=glyph, fill=color, font=ui.fonts.icon_small)
    return width


def badge_width(ui: t.Ui, plan: Plan) -> float:
    return ui.fonts.tiny.measure(plan.label.upper()) + (2 * BADGE_PAD + ICON_SIZE + ICON_GAP) * ui.s


def draw_plan_badge(canvas: tk.Canvas, ui: t.Ui, x: float, cy: float, plan: Plan, height: float = 17) -> float:
    """Icon + plan name in a tinted pill, left edge at x. Returns the pill's width."""
    s = ui.s
    fg, bg = t.plan_colors(plan.kind)
    width, h = badge_width(ui, plan), height * s
    put(canvas, x, cy - h / 2, ui.shapes.rounded(width, h, 5 * s, bg))
    draw_plan_icon(canvas, ui, x + BADGE_PAD * s, cy, plan.kind, fg)
    canvas.create_text(x + (BADGE_PAD + ICON_SIZE + ICON_GAP) * s, cy, text=plan.label.upper(), anchor="w", fill=fg,
                       font=ui.fonts.tiny)
    return width


def draw_plan_text(canvas: tk.Canvas, ui: t.Ui, x: float, cy: float, plan: Plan | None, *, color: str,
                   font: tkfont.Font, anchor: str = "w", fallback: str = "Unknown") -> None:
    """Icon followed by the plan name as plain text (for places without a pill)."""
    s = ui.s
    if plan is None:
        canvas.create_text(x, cy, text=fallback, anchor=anchor, fill=color, font=font)
        return
    icon, gap = (ICON_SIZE + 1) * s, 6 * s
    left = x - (icon + gap + font.measure(plan.label)) / 2 if anchor == "center" else x
    draw_plan_icon(canvas, ui, left, cy, plan.kind, color, ICON_SIZE + 1)
    canvas.create_text(left + icon + gap, cy, text=plan.label, anchor="w", fill=color, font=font)
