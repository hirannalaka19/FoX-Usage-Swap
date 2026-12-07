"""Gemini account card and compact row.

A Gemini account is a Google account that Antigravity signs in with. The cards
share the Claude card's look and its ring gauges (5-hour and weekly quota), and
add the Antigravity programs signed in with the account and the models it can
use. Switching goes through Antigravity Manager; there is no rename, re-login or
drag to reorder here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import ui_icons as icons
import ui_theme as t
from antigravity_data import AgAccount, Host, Model
from cswap_data import format_age, format_countdown
from ui_card import ICON_CHECK, ICON_COPY, ICON_MORE, ICON_SWITCH, ICON_WARN, AccountCard
from ui_compact import ROW_HEIGHT, CompactRow
from ui_details import ICON_DOWN, ICON_UP
from ui_logos import draw_avatar
from ui_plan import badge_width, draw_plan_badge, draw_sparkle
from ui_shapes import put
from ui_widgets import ButtonItems, canvas_button, hover_bind

BRAND_LABEL = "GEMINI"
IN_USE = "IN USE"
BEST = "BEST NEXT"
SPARKLE = 12                      # logical px of the Gemini sparkle in tags
MODEL_ROW_H = 24


@dataclass(frozen=True)
class AgCardView:
    """Everything an Antigravity card shows; equal views draw the same."""
    account: AgAccount
    minute: int
    width: int
    hosts: tuple[Host, ...] = ()      # Antigravity programs signed in with this account
    target: str = "all"               # where a switch applies
    command: str = ""
    expanded: bool = False
    recommended: bool = False         # the Gemini account with the most room, not in use
    auto_pct: None = None             # the shared gauges read it; Antigravity has no auto-switch here


def hosts_text(hosts: tuple[Host, ...]) -> str:
    """'Antigravity App and CLI'."""
    names = [h.short for h in hosts]
    if not names:
        return ""
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"Antigravity {joined}"


def uses(hosts: tuple[Host, ...]) -> str:
    """'Antigravity App uses' / 'Antigravity App and CLI use'."""
    return f"{hosts_text(hosts)} {'uses' if len(hosts) == 1 else 'use'}"


def model_line(model: Model, now: datetime) -> str:
    """'62% left · resets in 3h 10m' for one model."""
    left = f"{model.pct_left:.0f}% left"
    countdown = format_countdown(model.resets_at, now) if model.pct_left < 100 else ""
    return f"{left} · resets in {countdown}" if countdown and countdown != "reset" else left


class AntigravityCard(AccountCard):
    kind = "ag_card"

    def draw(self) -> int:
        s = self.s
        self._frames = {}
        y = self._draw_header(16 * s)
        y = self._draw_blocked(y)
        y = self._draw_gauges(y)
        y = self._draw_models_row(y) + 10 * s
        if self.view.expanded:
            y = self._draw_models(y) + 10 * s
        y = self._draw_command(y)
        height = int(y + 16 * s)
        self.hover_background(self.w, height, 16 * s, bool(self.view.hosts))
        return height

    # ----- header -----
    def _draw_header(self, y: float) -> float:
        s, pad, a, f = self.s, self.pad, self.acct, self.f
        d = 40 * s
        draw_avatar(self, self.ui, pad, y, d, "gemini")
        x = pad + d + 12 * s
        menu_x = self.w - pad - 30 * s
        canvas_button(self, self.ui, (menu_x, y + 5 * s, self.w - pad, y + 35 * s), tag="menu",
                      icon=ICON_MORE, fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_3, tip="More actions",
                      command=lambda: self.open_menu(self.w - pad - 180 * s, 56 * s))
        right = self._draw_tags(menu_x - 6 * s, y, x + 120 * s)
        name = t.ellipsize(f.name, a.name, right - x - 8 * s)
        self.create_text(x, y + 11 * s, text=name, anchor="w", fill=t.TEXT, font=f.name)
        cy, ex = y + 30 * s, x
        if a.plan:
            ex += draw_plan_badge(self, self.ui, ex, cy, a.plan) + 7 * s
        self.create_text(ex, cy, text=t.ellipsize(f.body, a.email, self.w - ex - pad), anchor="w",
                         fill=t.MUTED, font=f.body)
        return y + d + 16 * s

    def _draw_tags(self, right: float, y: float, keep_left: float) -> float:
        """'IN USE' (when signed in somewhere) and 'GEMINI', from the right edge."""
        s, f = self.s, self.f
        tags = [(BRAND_LABEL, t.GEMINI_BLUE, t.GEMINI_BLUE_SOFT, None, "Gemini account, used by Antigravity")]
        if self.view.recommended:
            tags.insert(0, (BEST, t.GREEN, t.GREEN_SOFT, icons.ARROW_UP, "Has the most room left"))
        if self.view.hosts:
            tags.insert(0, (IN_USE, t.BRAND, t.BRAND_SOFT, ICON_CHECK, f"{uses(self.view.hosts)} it"))
        for i, (text, fg, bg, icon, tip) in enumerate(tags):
            full = f.tiny.measure(text) + 31 * s
            icon_only = right - full < keep_left
            pw = 22 * s if icon_only else full
            tag = f"agtag{i}"
            put(self, right - pw, y + 2 * s, self.shapes.rounded(pw, 20 * s, 10 * s, bg), tags=(tag,))
            icon_x = right - pw / 2 if icon_only else right - pw + 14 * s
            if icon is None:
                draw_sparkle(self, self.ui, icon_x - SPARKLE * s / 2, y + 12 * s, SPARKLE, tags=(tag,))
            else:
                self.create_text(icon_x, y + 12 * s, text=icon, fill=fg, font=f.icon_small, tags=(tag,))
            if not icon_only:
                self.create_text(right - pw + 23 * s, y + 12 * s, text=text, anchor="w", fill=fg, font=f.tiny,
                                 tags=(tag,))
            hover_bind(self, tag, tip=tip, cursor="arrow")
            right -= pw + 5 * s
        return right

    def _draw_blocked(self, y: float) -> float:
        reason = self.acct.blocked
        if reason is None:
            return y
        s, pad, f = self.s, self.pad, self.f
        h = 40 * s
        put(self, pad, y, self.shapes.rounded(self.w - 2 * pad, h, 10 * s, t.RED_SOFT))
        self.create_text(pad + 18 * s, y + h / 2, text=ICON_WARN, fill=t.RED, font=f.icon)
        self.create_text(pad + 38 * s, y + h / 2, text=t.ellipsize(f.strong, reason, self.w - 2 * pad - 46 * s),
                         anchor="w", fill=t.RED, font=f.strong)
        return y + h + 14 * s

    # ----- models -----
    def _draw_models_row(self, y: float) -> float:
        """'8 models · checked 2m ago' and the Models toggle."""
        s, f, pad, a = self.s, self.f, self.pad, self.acct
        expanded = self.view.expanded
        bw = f.small.measure("Models") + 34 * s
        x2 = self.w - pad
        canvas_button(self, self.ui, (x2 - bw, y, x2, y + 26 * s), tag="models", label="Models",
                      icon=ICON_UP if expanded else ICON_DOWN, fg=t.MUTED, radius=7 * s, font=f.small,
                      command=lambda: self.actions.toggle_details(a),
                      tip="Hide the models" if expanded else "Models this account can use")
        usable = len(a.usable_models)
        text = f"{usable} model{'' if usable == 1 else 's'} to use"
        if a.updated_at is not None:
            text += f" · checked {format_age(a.updated_at, self.now)}"
        self.create_text(pad, y + 13 * s, text=icons.CHIP, anchor="w", fill=t.FAINT, font=f.icon_small)
        tx = pad + f.icon_small.measure(icons.CHIP) + 5 * s
        self.create_text(tx, y + 13 * s, text=t.ellipsize(f.small, text, x2 - bw - 8 * s - tx), anchor="w",
                         fill=t.FAINT, font=f.small)
        return y + 26 * s

    def _draw_models(self, y: float) -> float:
        s, f, pad, a = self.s, self.f, self.pad, self.acct
        w = self.w - 2 * pad
        models, others = a.usable_models, a.other_models
        rows = max(1, len(models))
        x1, x2 = pad + 14 * s, pad + w - 14 * s
        bottom = y + (34 + MODEL_ROW_H * rows) * s
        self.create_text(x1, y + 18 * s, text="CAN USE", anchor="w", fill=t.FAINT, font=f.tiny)
        cy = y + 34 * s + MODEL_ROW_H * s / 2
        if not models:
            self.create_text(x1, cy, text="No models reported yet", anchor="w", fill=t.FAINT, font=f.small)
        for model in models:
            self._model_row(model, x1, x2, cy)
            cy += MODEL_ROW_H * s
        if others:
            oy = bottom + 6 * s
            self.create_text(x1, oy + 6 * s, text="NOT ON THIS PLAN", anchor="w", fill=t.FAINT, font=f.tiny)
            item = self.create_text(x1, oy + 16 * s, text=", ".join(m.name for m in others), anchor="nw",
                                    fill=t.MUTED, font=f.small, width=x2 - x1)
            bottom = self.bbox(item)[3]
        h = bottom - y + 12 * s
        self.tag_lower(put(self, pad, y, self.shapes.rounded(w, h, 10 * s, t.SURFACE_2)))
        return y + h

    def _model_row(self, model: Model, x1: float, x2: float, cy: float) -> None:
        s, f = self.s, self.f
        detail = model_line(model, self.now)
        detail_w = f.small.measure(detail)
        used = 100.0 - model.pct_left
        color = t.usage_color(used, None)
        self.create_text(x1, cy, text="●", anchor="w", fill=color, font=f.tiny)
        name_x = x1 + 14 * s
        self.create_text(name_x, cy, text=t.ellipsize(f.body, model.name, x2 - detail_w - 12 * s - name_x),
                         anchor="w", fill=t.TEXT, font=f.body)
        self.create_text(x2, cy, text=detail, anchor="e", fill=t.MUTED if used < 50 else color, font=f.small)

    # ----- switch -----
    def _draw_command(self, y: float) -> float:
        s, pad, f = self.s, self.pad, self.f
        h = 40 * s
        put(self, pad, y, self.shapes.rounded(self.w - 2 * pad, h, 10 * s, t.BG, t.EDGE, s))
        right = self.w - pad - 5 * s
        cw = 34 * s
        copy = canvas_button(self, self.ui, (right - cw, y + 5 * s, right, y + h - 5 * s), tag="copy",
                             icon=ICON_COPY, fg=t.BLUE, bg=t.BLUE_SOFT, hover=t.BLUE_HOVER, radius=7 * s,
                             tip="Copy the switch command", command=lambda: self._copy(copy))
        self.create_text(pad + 14 * s, y + h / 2, text="›", anchor="w", fill=t.BRAND, font=f.mono)
        cmd = t.ellipsize(f.mono, self.view.command, right - cw - pad - 34 * s)
        self.create_text(pad + 28 * s, y + h / 2, text=cmd, anchor="w", fill=t.TEXT, font=f.mono, tags=("cmd",))
        self.tag_bind("cmd", "<Double-Button-1>", lambda _e: self._copy(copy))
        return self._draw_switch_row(y + h + 8 * s)

    def _draw_switch_row(self, y: float) -> float:
        s, pad, a, view = self.s, self.pad, self.acct, self.view
        h = 38 * s
        if view.hosts:
            self._status_bar(y, h, f"{uses(view.hosts)} this account", t.BRAND, t.BRAND_SOFT, ICON_CHECK)
        elif a.blocked:
            self._status_bar(y, h, "Fix it in Antigravity Manager first", t.MUTED, t.SURFACE_2, None)
        else:
            canvas_button(self, self.ui, (pad, y, self.w - pad, y + h), tag="switch",
                          label="Switch to this account", icon=ICON_SWITCH, fg=t.ON_SOLID,
                          bg=t.BRAND_SOLID, hover=t.BRAND_SOLID_HOVER, radius=10 * s,
                          command=lambda: self.actions.switch(a))
        return y + h

    def _copy(self, items: ButtonItems) -> None:
        self.actions.copy(self.view.command)
        if items.icon is not None:
            self.itemconfigure(items.icon, text=ICON_CHECK, fill=t.GREEN)
            self.later(1400, lambda: self.itemconfigure(items.icon, text=ICON_COPY, fill=t.BLUE))


class AntigravityRow(CompactRow):
    kind = "ag_row"

    def draw(self) -> int:
        s, view = self.s, self.view
        w, h, pad = view.width, int(ROW_HEIGHT * s), 14 * s
        self.hover_background(w, h, 14 * s, bool(view.hosts))
        d = 34 * s
        draw_avatar(self, self.ui, pad, (h - d) / 2, d, "gemini")
        size = 30 * s
        y1 = (h - size) / 2
        canvas_button(self, self.ui, (w - pad - size, y1, w - pad, y1 + size), tag="menu", icon=ICON_MORE,
                      fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_3, tip="More actions",
                      command=lambda: self.open_menu(view.width - 196 * s, h - 6 * s))
        right = self._draw_switch(w - pad - size - 4 * s, h)
        x = pad + d + 11 * s
        self._draw_ag_title(x, right, 21 * s)
        self._draw_meters(x, right, 45 * s)
        return h

    def _draw_switch(self, right: float, h: float) -> float:
        s, a, view = self.s, self.acct, self.view
        size = 30 * s
        y1 = (h - size) / 2
        if view.hosts or a.blocked:
            return right - 4 * s
        canvas_button(self, self.ui, (right - size, y1, right, y1 + size), tag="switch", icon=ICON_SWITCH,
                      fg=t.BRAND, bg=t.BRAND_SOFT, hover=t.BRAND_HOVER, tip=f"Switch Antigravity to {a.name}",
                      command=lambda: self.actions.switch(a))
        return right - size - 8 * s

    def _draw_ag_title(self, x: float, right: float, cy: float) -> None:
        s, f, a, view = self.s, self.f, self.acct, self.view
        text, fg, bg = ((IN_USE, t.BRAND, t.BRAND_SOFT) if view.hosts
                        else (BEST, t.GREEN, t.GREEN_SOFT) if view.recommended
                        else (BRAND_LABEL, t.GEMINI_BLUE, t.GEMINI_BLUE_SOFT))
        chip_w = f.tiny.measure(text) + 25 * s
        plan_w = badge_width(self.ui, a.plan) + 5 * s if a.plan else 0
        name = t.ellipsize(f.strong, a.name, max(40 * s, right - x - chip_w - plan_w - 5 * s))
        self.create_text(x, cy, text=name, anchor="w", fill=t.TEXT, font=f.strong, tags=("name",))
        tip = f"{a.email} · {uses(view.hosts)} it" if view.hosts else f"{a.email} · Gemini account"
        hover_bind(self, "name", tip=tip, cursor="arrow")
        cx = x + f.strong.measure(name) + 7 * s
        if cx + chip_w <= right:
            put(self, cx, cy - 8 * s, self.shapes.rounded(chip_w, 16 * s, 5 * s, bg))
            if view.hosts or view.recommended:
                self.create_text(cx + 11 * s, cy, text=ICON_CHECK if view.hosts else icons.ARROW_UP, fill=fg,
                                 font=f.icon_small)
            else:
                draw_sparkle(self, self.ui, cx + 5 * s, cy, 11)
            self.create_text(cx + 19 * s, cy, text=text, anchor="w", fill=fg, font=f.tiny)
            cx += chip_w + 5 * s
        if a.plan and cx + badge_width(self.ui, a.plan) <= right:
            draw_plan_badge(self, self.ui, cx, cy, a.plan, height=16)
