"""Overview card (all accounts in one bar + show all / show less) and the loading skeleton."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import ui_icons as icons
import ui_theme as t
from ui_shapes import put
from ui_widgets import canvas_button, hover_bind, reset_canvas

ICON_DOWN = ""
ICON_UP = ""
MAX_LABELLED = 4


@dataclass(frozen=True)
class OverviewItem:
    number: int
    name: str
    used: float | None        # tightest limit, percent used; None when unknown
    active: bool


@dataclass(frozen=True)
class OverviewView:
    width: int
    items: tuple[OverviewItem, ...]
    showing_all: bool


def room_summary(items: tuple[OverviewItem, ...]) -> str:
    known = [i for i in items if i.used is not None]
    with_room = sum(1 for i in known if i.used < t.CRIT_PCT)
    if not known:
        return "no usage data yet"
    average = sum(100 - i.used for i in known) / len(known)
    return f"{with_room} of {len(items)} have room · {average:.0f}% left on average"


class OverviewCard(tk.Canvas):
    """Every account as one segment of a bar, with the button that expands or collapses the list."""

    def __init__(self, parent: tk.Misc, ui: t.Ui, on_toggle: Callable[[], None],
                 on_pick: Callable[[int], None]) -> None:
        super().__init__(parent, width=10, height=10, bg=t.BG, highlightthickness=0, bd=0)
        self.ui, self.on_toggle, self.on_pick = ui, on_toggle, on_pick
        self.view: OverviewView | None = None

    def show(self, view: OverviewView) -> bool:
        if view == self.view:
            return False
        self.view = view
        reset_canvas(self)
        self.configure(width=view.width, height=self._draw(view))
        return True

    def _draw(self, view: OverviewView) -> int:
        s, f, shapes = self.ui.s, self.ui.fonts, self.ui.shapes
        w, pad = view.width, 18 * s
        labelled = len(view.items) <= MAX_LABELLED
        height = int((132 if labelled else 114) * s)
        put(self, 0, 0, shapes.rounded(w, height, 16 * s, t.SURFACE, t.EDGE, s))
        self.create_text(pad + 6 * s, 22 * s, text=icons.PEOPLE, fill=t.FAINT, font=f.icon_small)
        self.create_text(pad + 17 * s, 22 * s, text="ALL ACCOUNTS", anchor="w", fill=t.FAINT, font=f.tiny)
        self.create_text(w - pad, 22 * s, text=room_summary(view.items), anchor="e", fill=t.MUTED, font=f.small)
        gap, bar_h, y = 5 * s, 10 * s, 40 * s
        count = max(1, len(view.items))
        seg_w = (w - 2 * pad - gap * (count - 1)) / count
        for i, item in enumerate(view.items):
            x = pad + (seg_w + gap) * i
            tag = f"seg{i}"
            put(self, x, y, shapes.rounded(seg_w, bar_h, bar_h / 2, t.TRACK), tags=(tag,))
            if item.used is not None and item.used > 0:
                fill = max(bar_h, seg_w * min(item.used, 100.0) / 100.0)
                put(self, x, y, shapes.rounded(fill, bar_h, bar_h / 2, t.usage_color(item.used)), tags=(tag,))
            if item.active:
                put(self, x + seg_w / 2 - 3 * s, y - 9 * s, shapes.circle(6 * s, t.BRAND))
            used = "usage unknown" if item.used is None else f"{item.used:.0f}% used"
            tip = f"{item.name} · {used}" + (" · in use" if item.active else " · click to switch")
            hover_bind(self, tag, tip=tip, cursor="arrow" if item.active else "hand2")
            if not item.active:
                self.tag_bind(tag, "<ButtonRelease-1>", lambda _e, n=item.number: self.on_pick(n))
            if labelled:
                name = t.ellipsize(f.small, item.name, seg_w)
                self.create_text(x + seg_w / 2, y + 24 * s, text=name, font=f.small,
                                 fill=t.TEXT if item.active else t.MUTED)
        by = (76 if labelled else 60) * s
        hidden = len(view.items) - 1
        if view.showing_all:
            label, icon = "Show only the account in use", ICON_UP
        else:
            label, icon = f"Show all accounts · {hidden} more", ICON_DOWN
        canvas_button(self, self.ui, (pad, by, w - pad, by + 38 * s), tag="toggle", label=label, icon=icon,
                      fg=t.TEXT, bg=t.SURFACE_2, hover=t.SURFACE_3, radius=10 * s, command=self.on_toggle,
                      tip="Ctrl+L")
        return height


class Skeleton(tk.Canvas):
    """Grey placeholder in the shape of an account card, shown while the first load runs."""

    def __init__(self, parent: tk.Misc, ui: t.Ui, width: int) -> None:
        s, shapes = ui.s, ui.shapes
        height = int(330 * s)
        super().__init__(parent, width=width, height=height, bg=t.BG, highlightthickness=0, bd=0)
        pad, block = 18 * s, t.SURFACE_2
        put(self, 0, 0, shapes.rounded(width, height, 16 * s, t.SURFACE, t.EDGE, s))
        put(self, pad, 16 * s, shapes.circle(40 * s, block))
        put(self, pad + 52 * s, 20 * s, shapes.rounded(130 * s, 13 * s, 6 * s, block))
        put(self, pad + 52 * s, 41 * s, shapes.rounded(190 * s, 11 * s, 5 * s, block))
        for i in range(2):
            cx = pad + (width - 2 * pad) * (i + 0.5) / 2
            put(self, cx - 38 * s, 78 * s, shapes.ring(76 * s, 7 * s, 0, block, block))
            put(self, cx - 28 * s, 168 * s, shapes.rounded(56 * s, 11 * s, 5 * s, block))
            put(self, cx - 38 * s, 186 * s, shapes.rounded(76 * s, 9 * s, 4 * s, block))
        put(self, pad, 226 * s, shapes.rounded(width - 2 * pad, 40 * s, 10 * s, block))
        put(self, pad, 274 * s, shapes.rounded(width - 2 * pad, 38 * s, 10 * s, block))
        self.create_text(width / 2, 245 * s, text="Reading your accounts from cswap…", fill=t.FAINT,
                         font=ui.fonts.small)
