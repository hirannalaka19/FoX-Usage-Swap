"""The "In use now" card: the Claude and the Gemini account in use, side by side.

Each half has the account's logo, name, where it is used and its plan, a ring
for the 5-hour and the weekly limit (with the time to reset), and a button to
switch to the best account next. The app binds the clickable parts by tag.
"""

from __future__ import annotations

import tkinter as tk

import ui_theme as t
from in_use import InUse
from ui_logos import draw_logo
from ui_plan import draw_plan_badge
from ui_shapes import put

CARD_H = 226                  # logical px
TITLE = "IN USE NOW"
LOGO = 26
RING = 50
RING_SPOTS = {1: (0.5,), 2: (0.3, 0.7)}
NEXT_COLORS = {"claude": "BRAND", "gemini": "GEMINI_BLUE"}


def _gauges(canvas: tk.Canvas, ui: t.Ui, side: InUse, x0: float, col_w: float, cy: float) -> None:
    s, f = ui.s, ui.fonts
    if not side.gauges:
        canvas.create_text(x0 + col_w / 2, cy, text=side.note, fill=t.MUTED, font=f.small,
                           width=col_w - 36 * s, justify="center")
        return
    d = RING * s
    for spot, gauge in zip(RING_SPOTS[len(side.gauges)], side.gauges):
        cx = x0 + col_w * spot
        put(canvas, cx - d / 2, cy - d / 2, ui.shapes.ring(d, 5 * s, gauge.pct, t.usage_color(gauge.pct), t.TRACK))
        canvas.create_text(cx, cy, text=f"{gauge.pct:.0f}%", fill=t.TEXT, font=f.strong)
        canvas.create_text(cx, cy + d / 2 + 11 * s, text=gauge.label, fill=t.MUTED, font=f.strong)
        canvas.create_text(cx, cy + d / 2 + 25 * s, text=gauge.resets, fill=t.FAINT, font=f.tiny)


def _next_button(canvas: tk.Canvas, ui: t.Ui, side: InUse, left: float, top: float, width: float,
                 tag: str) -> None:
    s, f = ui.s, ui.fonts
    h = 26 * s
    tags = (tag,) if side.best else ()
    put(canvas, left, top, ui.shapes.rounded(width, h, 13 * s, t.SURFACE), tags=tags)
    if side.best:
        text = t.ellipsize(f.strong, f"Next: {side.best}  ›", width - 20 * s)
        fill = t.color(NEXT_COLORS[side.kind])
    else:
        text, fill = "No better account now", t.FAINT
    canvas.create_text(left + width / 2, top + h / 2, text=text, fill=fill, font=f.strong, tags=tags)


def _side(canvas: tk.Canvas, ui: t.Ui, side: InUse, x0: float, y: float, col_w: float,
          next_tag: str, where_tag: str) -> None:
    s, f = ui.s, ui.fonts
    left, inner = x0 + 14 * s, col_w - 28 * s
    draw_logo(canvas, ui, left, y + 46 * s, side.kind, LOGO, tags=(where_tag,))
    tx = left + (LOGO + 9) * s
    canvas.create_text(tx, y + 38 * s, text=t.ellipsize(f.title, side.name, left + inner - tx), anchor="w",
                       fill=t.TEXT, font=f.title, tags=(where_tag,))
    canvas.create_text(tx, y + 56 * s, text=t.ellipsize(f.small, side.where, left + inner - tx), anchor="w",
                       fill=t.FAINT, font=f.small, tags=(where_tag,))
    if side.plan is not None:
        draw_plan_badge(canvas, ui, left, y + 80 * s, side.plan)
    _gauges(canvas, ui, side, x0, col_w, y + 124 * s)
    _next_button(canvas, ui, side, left, y + 188 * s, inner, next_tag)


def draw_now_card(canvas: tk.Canvas, ui: t.Ui, x: float, y: float, width: float, sides: tuple[InUse, ...],
                  next_tags: tuple[str, ...] = ("best", "agbest"),
                  where_tags: tuple[str, ...] = ("auto", "agnow")) -> float:
    """The card at (x, y), `width` wide; returns its height. Side i's Next button is tagged next_tags[i],
    its logo, name and place where_tags[i]."""
    s, f = ui.s, ui.fonts
    h = CARD_H * s
    put(canvas, x, y, ui.shapes.rounded(width, h, 14 * s, t.SURFACE_2))
    canvas.create_text(x + 14 * s, y + 15 * s, text=TITLE, anchor="w", fill=t.FAINT, font=f.tiny)
    col_w = width / len(sides)
    for i, side in enumerate(sides):
        x0 = x + col_w * i
        if i:
            canvas.create_line(x0, y + 30 * s, x0, y + h - 12 * s, fill=t.EDGE)
        _side(canvas, ui, side, x0, y, col_w, next_tags[i], where_tags[i])
    return h
