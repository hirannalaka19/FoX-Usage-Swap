"""The "In use now" card: the Claude and the Gemini account in use, side by side.

Each half is headed by the program the account is used in (VSCode for Claude,
Antigravity for Gemini) with that program's logo, the account's email small
below it, then its plan and status, a ring for the 5-hour and the weekly limit
(with the time to reset), and a button to switch to the best account next. The
app binds the clickable parts by tag.
"""

from __future__ import annotations

import tkinter as tk

import ui_theme as t
from in_use import InUse
from program_icons import PROGRAM_NAMES, PROGRAM_OF
from ui_logos import draw_logo
from ui_plan import draw_plan_badge
from ui_shapes import put

CARD_H = 270                  # logical px
TITLE = "IN USE NOW"
LOGO = 30
SIDE_PAD = 12
LOGO_GAP = 8
RING = 64
RING_GAP = 8                 # least space between two rings
RING_SPOTS = {1: (0.5,), 2: (0.3, 0.7), 3: (0.18, 0.5, 0.82)}
NEXT_COLORS = {"claude": "BRAND", "gemini": "GEMINI_BLUE"}
# Rows of a side, from the card's top (logical px)
HEAD_Y, LOGO_Y, ACCOUNT_Y, STATUS_Y, RINGS_Y, NEXT_Y = 44, 48, 76, 98, 154, 222
NEXT_H = 36


def fit_email(fonts: tuple, text: str, width: float) -> tuple[object, str]:
    """The first font the whole text fits in; else the last font with the middle of the name cut
    (the domain is kept, so it stays recognisable)."""
    for font in fonts:
        if font.measure(text) <= width:
            return font, text
    font = fonts[-1]
    local, at, domain = text.rpartition("@")
    if not at or font.measure(f"…@{domain}") > width:
        return font, t.ellipsize(font, text, width)
    head, tail = local[: (len(local) + 1) // 2], local[(len(local) + 1) // 2:]
    while head or tail:
        shown = f"{head}…{tail}@{domain}"
        if font.measure(shown) <= width:
            return font, shown
        head, tail = (head[:-1], tail) if len(head) >= len(tail) else (head, tail[1:])
    return font, f"…@{domain}"


def program_of(side: InUse) -> tuple[str, str]:
    """The program the side's account is used in: (logo kind, name)."""
    kind = PROGRAM_OF[side.kind]
    return kind, PROGRAM_NAMES[kind]


def _gauges(canvas: tk.Canvas, ui: t.Ui, side: InUse, x0: float, col_w: float, cy: float) -> None:
    s, f = ui.s, ui.fonts
    if not side.gauges:
        canvas.create_text(x0 + col_w / 2, cy, text=side.note, fill=t.MUTED, font=f.small,
                           width=col_w - 36 * s, justify="center")
        return
    spots = RING_SPOTS[len(side.gauges)]
    gap = min((b - a for a, b in zip(spots, spots[1:])), default=1.0) * col_w
    d = min(RING * s, gap - RING_GAP * s)            # three rings in a narrow window must not touch
    pct_font = f.gauge if d >= RING * s * 0.9 else f.strong
    for spot, gauge in zip(spots, side.gauges):
        cx = x0 + col_w * spot
        color = t.usage_color(gauge.pct, t.VIOLET if gauge.model else None)
        put(canvas, cx - d / 2, cy - d / 2, ui.shapes.ring(d, 6 * s, gauge.pct, color, t.TRACK))
        canvas.create_text(cx, cy, text=f"{gauge.pct:.0f}%", fill=t.TEXT, font=pct_font)
        label = t.ellipsize(f.strong, gauge.label, col_w * 0.3)
        canvas.create_text(cx, cy + d / 2 + 12 * s, text=label, fill=t.VIOLET if gauge.model else t.MUTED,
                           font=f.strong)
        canvas.create_text(cx, cy + d / 2 + 27 * s, text=gauge.resets, fill=t.FAINT, font=f.tiny)


def _next_button(canvas: tk.Canvas, ui: t.Ui, side: InUse, left: float, top: float, width: float,
                 tag: str) -> None:
    s, f = ui.s, ui.fonts
    h = NEXT_H * s
    tags = (tag,) if side.best else ()
    put(canvas, left, top, ui.shapes.rounded(width, h, h / 2, t.SURFACE), tags=tags)
    if not side.best:
        canvas.create_text(left + width / 2, top + h / 2, text="No better account now", fill=t.FAINT,
                           font=f.strong)
        return
    canvas.create_text(left + width / 2, top + 11 * s, text="Next  ›", fill=t.color(NEXT_COLORS[side.kind]),
                       font=f.strong, tags=tags)
    font, email = fit_email((f.small, f.tiny), side.best, width - 20 * s)
    canvas.create_text(left + width / 2, top + 25 * s, text=email, fill=t.MUTED, font=font, tags=tags)


def _side(canvas: tk.Canvas, ui: t.Ui, side: InUse, x0: float, y: float, col_w: float,
          next_tag: str, where_tag: str, status_tag: str) -> None:
    s, f = ui.s, ui.fonts
    left, inner = x0 + SIDE_PAD * s, col_w - 2 * SIDE_PAD * s
    right = left + inner
    logo_kind, program = program_of(side)
    draw_logo(canvas, ui, left, y + LOGO_Y * s, logo_kind, LOGO, tags=(where_tag,))
    tx = left + (LOGO + LOGO_GAP) * s
    canvas.create_text(tx, y + HEAD_Y * s, text=t.ellipsize(f.big, program, right - tx), anchor="w",
                       fill=t.TEXT, font=f.big, tags=(where_tag,))
    font, email = fit_email((f.small, f.tiny), side.name, inner)     # under the logo too: emails are long
    canvas.create_text(left, y + ACCOUNT_Y * s, text=email, anchor="w", fill=t.MUTED, font=font,
                       tags=(where_tag,))
    sx = left
    if side.plan is not None:
        sx += draw_plan_badge(canvas, ui, left, y + STATUS_Y * s, side.plan) + 8 * s
    if side.where:
        canvas.create_text(sx, y + STATUS_Y * s, text=t.ellipsize(f.small, side.where, right - sx), anchor="w",
                           fill=t.FAINT, font=f.small, tags=(status_tag,))
    _gauges(canvas, ui, side, x0, col_w, y + RINGS_Y * s)
    _next_button(canvas, ui, side, left, y + NEXT_Y * s, inner, next_tag)


def draw_now_card(canvas: tk.Canvas, ui: t.Ui, x: float, y: float, width: float, sides: tuple[InUse, ...],
                  next_tags: tuple[str, ...] = ("best", "agbest"),
                  where_tags: tuple[str, ...] = ("now", "agnow"),
                  status_tags: tuple[str, ...] = ("auto", "agauto")) -> float:
    """The card at (x, y), `width` wide; returns its height. Side i's Next button is tagged next_tags[i],
    its program and account where_tags[i], its status (the auto-switch toggle) status_tags[i]."""
    s, f = ui.s, ui.fonts
    h = CARD_H * s
    put(canvas, x, y, ui.shapes.rounded(width, h, 14 * s, t.SURFACE_2))
    canvas.create_text(x + 14 * s, y + 15 * s, text=TITLE, anchor="w", fill=t.FAINT, font=f.tiny)
    col_w = width / len(sides)
    for i, side in enumerate(sides):
        x0 = x + col_w * i
        if i:
            canvas.create_line(x0, y + 30 * s, x0, y + h - 12 * s, fill=t.EDGE)
        _side(canvas, ui, side, x0, y, col_w, next_tags[i], where_tags[i], status_tags[i])
    return h
