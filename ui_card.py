"""One account card: avatar, status, ring gauges, re-login banner, switch command."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import ui_theme as t
from cswap_data import (
    Account, Spend, Window, describe_problem, format_clock, format_countdown, format_moment,
)
from ui_details import draw_details, draw_info_row
from ui_shapes import Shapes
from ui_widgets import ButtonItems, canvas_button

ICON_COPY = ""
ICON_CHECK = ""
ICON_MORE = ""
ICON_WARN = ""
ICON_SWITCH = ""
COPIED_FEEDBACK_MS = 1400

GAUGE_LABELS = {"five_hour": "5-hour", "seven_day": "7-day"}


@dataclass(frozen=True)
class CardActions:
    copy: Callable[[str], None]
    switch: Callable[[Account], None]
    relogin: Callable[[Account], None]
    rename: Callable[[Account], None]
    toggle_details: Callable[[Account], None]
    menu: Callable[[Account, int, int], None]


class AccountCard(tk.Canvas):
    def __init__(self, parent: tk.Misc, account: Account, *, shapes: Shapes, fonts: t.Fonts,
                 scale: float, width: int, now: datetime, recommended: bool,
                 actions: CardActions, expanded: bool = False) -> None:
        super().__init__(parent, width=width, height=10, bg=t.BG, highlightthickness=0, bd=0)
        self.acct, self.shapes, self.f, self.s = account, shapes, fonts, scale
        self.w, self.now, self.recommended, self.actions = width, now, recommended, actions
        self.expanded = expanded
        self.pad = 18 * scale
        self.configure(height=self._draw())

    # ----- layout -----
    def _draw(self) -> int:
        s = self.s
        y = self._draw_header(16 * s)
        y = self._draw_banner(y)
        y = self._draw_gauges(y)
        if self.acct.spend:
            y = self._draw_spend(y, self.acct.spend)
        y = draw_info_row(self, self.shapes, self.f, s, account=self.acct, now=self.now,
                          x1=self.pad, x2=self.w - self.pad, y=y, expanded=self.expanded,
                          on_toggle=lambda: self.actions.toggle_details(self.acct)) + 12 * s
        if self.expanded:
            y = draw_details(self, self.shapes, self.f, s, account=self.acct, now=self.now,
                             x1=self.pad, x2=self.w - self.pad, y=y) + 12 * s
        y = self._draw_command(y)
        height = int(y + 16 * s)
        edge = t.ACTIVE_EDGE if self.acct.active else t.EDGE
        card = self.shapes.rounded(self.w, height, 16 * s, t.SURFACE, edge, 1.2 * s if self.acct.active else s)
        self.tag_lower(self.create_image(0, 0, image=card, anchor="nw"))
        return height

    def _draw_header(self, y: float) -> float:
        s, pad, a, f = self.s, self.pad, self.acct, self.f
        d = 40 * s
        color = t.avatar_color(a.email)
        self.create_image(pad, y, image=self.shapes.circle(d, color), anchor="nw")
        self.create_text(pad + d / 2, y + d / 2, text=t.initials(a.name), fill=t.BG, font=f.avatar)
        menu_x = self.w - pad - 30 * s
        canvas_button(self, self.shapes, f, (menu_x, y + 5 * s, self.w - pad, y + 35 * s), tag="menu",
                      icon=ICON_MORE, fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_3, radius=8 * s,
                      command=self._open_menu)
        right = menu_x - 6 * s
        for text, fg, bg in self._pills():
            pw = f.tiny.measure(text) + 16 * s
            self.create_image(right - pw, y + 2 * s, image=self.shapes.rounded(pw, 20 * s, 10 * s, bg), anchor="nw")
            self.create_text(right - pw / 2, y + 12 * s, text=text, fill=fg, font=f.tiny)
            right -= pw + 5 * s
        x = pad + d + 12 * s
        tag = f"#{a.number}"
        room = right - x - f.small.measure(tag) - 12 * s
        name = t.ellipsize(f.name, a.name, room)
        self.create_text(x, y + 11 * s, text=name, anchor="w", fill=t.TEXT, font=f.name, tags=("name",))
        self.tag_bind("name", "<Double-Button-1>", lambda _e: self.actions.rename(self.acct))
        self.create_text(x + f.name.measure(name) + 6 * s, y + 12 * s, text=tag, anchor="w", fill=t.FAINT, font=f.small)
        ex = x
        if a.plan:
            fg, bg = t.PLAN_COLORS.get(a.plan.kind, t.PLAN_COLORS["other"])
            label = a.plan.label.upper()
            cw = f.tiny.measure(label) + 14 * s
            chip = self.shapes.rounded(cw, 17 * s, 5 * s, bg)
            self.create_image(ex, y + 30 * s - 8.5 * s, image=chip, anchor="nw")
            self.create_text(ex + cw / 2, y + 30 * s, text=label, fill=fg, font=f.tiny)
            ex += cw + 7 * s
        email = t.ellipsize(f.body, a.email, self.w - ex - pad)
        self.create_text(ex, y + 30 * s, text=email, anchor="w", fill=t.MUTED, font=f.body)
        return y + d + 16 * s

    def _pills(self) -> list[tuple[str, str, str]]:
        pills: list[tuple[str, str, str]] = []
        if self.acct.active:
            pills.append(("ACTIVE", t.BRAND, t.BRAND_SOFT))
        if self.recommended:
            pills.append(("BEST NEXT", t.GREEN, t.GREEN_SOFT))
        if self.acct.has_fable:
            pills.append(("FABLE", t.VIOLET, t.VIOLET_SOFT))
        if self.acct.settings and self.acct.settings.disabled:
            pills.append(("PAUSED", t.MUTED, t.SURFACE_3))
        return pills

    def _open_menu(self) -> None:
        x = self.winfo_rootx() + int(self.w - self.pad - 180 * self.s)
        y = self.winfo_rooty() + int(56 * self.s)
        self.actions.menu(self.acct, x, y)

    # ----- re-login / status banner -----
    def _draw_banner(self, y: float) -> float:
        a, s, pad, f = self.acct, self.s, self.pad, self.f
        problem = describe_problem(a, self.now)
        if problem is None:
            return y
        bad = problem.severity == "bad"
        tint, color = (t.RED_SOFT, t.RED) if bad else (t.AMBER_SOFT, t.AMBER)
        h = 48 * s
        self.create_image(pad, y, image=self.shapes.rounded(self.w - 2 * pad, h, 10 * s, tint), anchor="nw")
        self.create_text(pad + 18 * s, y + h / 2, text=ICON_WARN, fill=color, font=f.icon)
        right = self.w - pad - 8 * s
        if problem.offer_relogin:
            bw = f.strong.measure("Re-login") + 30 * s
            bg, hover = ("#b4373f", "#cc434b") if bad else ("#8a6412", "#a3770f")
            canvas_button(self, self.shapes, f, (right - bw, y + 9 * s, right, y + h - 9 * s), tag="relogin",
                          label="Re-login", fg=t.TEXT, bg=bg, hover=hover, radius=7 * s,
                          command=lambda: self.actions.relogin(self.acct))
            right -= bw + 8 * s
        room = right - pad - 38 * s
        self.create_text(pad + 38 * s, y + 16 * s, text=t.ellipsize(f.strong, problem.title, room),
                         anchor="w", fill=color, font=f.strong)
        detail = problem.detail or "waiting for fresh data"
        self.create_text(pad + 38 * s, y + 33 * s, text=t.ellipsize(f.small, detail, room),
                         anchor="w", fill=t.MUTED, font=f.small)
        return y + h + 14 * s

    # ----- gauges -----
    def _draw_gauges(self, y: float) -> float:
        windows = self.acct.windows
        if not windows:
            self.create_text(self.pad, y, text="No usage data yet", anchor="nw", fill=t.FAINT, font=self.f.body)
            return y + 28 * self.s
        col_w = (self.w - 2 * self.pad) / len(windows)
        for i, win in enumerate(windows):
            self._gauge(self.pad + col_w * (i + 0.5), y, win)
        return y + 142 * self.s

    def _gauge(self, cx: float, y: float, win: Window) -> None:
        s, f = self.s, self.f
        countdown = format_countdown(win.resets_at, self.now)
        expired = countdown == "reset"
        is_model = win.kind == "scoped"
        color = t.FAINT if expired else t.usage_color(win.pct, t.VIOLET if is_model else t.GREEN)
        marker = None if expired or win.expected_pct is None else win.expected_pct
        d = 76 * s
        ring = self.shapes.ring(d, 7 * s, 0 if expired else win.pct, color, t.TRACK, marker, t.MUTED)
        self.create_image(cx - d / 2, y, image=ring, anchor="nw")
        pct_text = f"{win.pct:.0f}%" if not expired else ("—" if self.acct.stale else "0%")
        self.create_text(cx, y + d / 2, text=pct_text, fill=t.TEXT if not expired else t.MUTED, font=f.gauge)
        ly = y + d + 14 * s
        label = GAUGE_LABELS.get(win.kind, win.label)
        self.create_text(cx, ly, text=label, fill=t.VIOLET if is_model else t.TEXT, font=f.strong)
        if expired:
            line1, line2 = "Reset", f"at {format_clock(win.resets_at, self.now)}"
            hint_color = t.FAINT
        else:
            line1 = f"in {countdown}" if countdown else "reset unknown"
            line2, hint_color = self._hint(win)
        self.create_text(cx, ly + 17 * s, text=line1, fill=t.MUTED, font=f.small)
        self.create_text(cx, ly + 33 * s, text=line2, fill=hint_color, font=f.small)

    def _hint(self, win: Window) -> tuple[str, str]:
        if win.pct >= 100 or (win.runs_out_at is not None and win.runs_out_at <= self.now):
            return "limit reached", t.RED
        if win.will_last is False:
            when = format_moment(win.runs_out_at, self.now)
            return (f"runs out {when}" if when else "may run out"), t.RED
        if win.ahead_of_pace is True:
            return "ahead of pace", t.AMBER
        if win.ahead_of_pace is False:
            return "on pace", t.GREEN
        return format_clock(win.resets_at, self.now), t.FAINT

    def _draw_spend(self, y: float, spend: Spend) -> float:
        s, pad, f = self.s, self.pad, self.f
        sym = "$" if spend.currency.upper() == "USD" else f"{spend.currency} "
        self.create_text(pad, y, text="Extra usage", anchor="nw", fill=t.TEXT, font=f.body)
        amount = f"{sym}{spend.used:,.2f} of {sym}{spend.limit:,.0f}"
        self.create_text(self.w - pad, y, text=amount, anchor="ne", fill=t.MUTED, font=f.strong)
        y += 22 * s
        track_w, h = self.w - 2 * pad, 6 * s
        self.create_image(pad, y, image=self.shapes.rounded(track_w, h, h / 2, t.TRACK), anchor="nw")
        fill_w = max(h, track_w * max(0.0, min(spend.pct, 100.0)) / 100.0)
        if spend.pct > 0:
            bar = self.shapes.rounded(fill_w, h, h / 2, t.usage_color(spend.pct, t.BLUE))
            self.create_image(pad, y, image=bar, anchor="nw")
        return y + 22 * s

    # ----- switch command -----
    def _draw_command(self, y: float) -> float:
        s, pad, f, a = self.s, self.pad, self.f, self.acct
        h = 40 * s
        field = self.shapes.rounded(self.w - 2 * pad, h, 10 * s, t.BG, t.EDGE, s)
        self.create_image(pad, y, image=field, anchor="nw")
        right = self.w - pad - 5 * s
        top, bottom = y + 5 * s, y + h - 5 * s
        cw = 34 * s
        copy = canvas_button(self, self.shapes, f, (right - cw, top, right, bottom), tag="copy",
                             icon=ICON_COPY, fg=t.BLUE, bg=t.BLUE_SOFT, hover=t.BLUE_HOVER,
                             radius=7 * s, command=lambda: self._copy(copy))
        self.create_text(pad + 14 * s, y + h / 2, text="›", anchor="w", fill=t.BRAND, font=f.mono)
        room = right - cw - pad - 34 * s
        cmd = t.ellipsize(f.mono, a.switch_command, room)
        self.create_text(pad + 28 * s, y + h / 2, text=cmd, anchor="w", fill=t.TEXT, font=f.mono, tags=("cmd",))
        self.tag_bind("cmd", "<Double-Button-1>", lambda _e: self._copy(copy))
        return self._draw_switch_row(y + h + 8 * s)

    def _draw_switch_row(self, y: float) -> float:
        """Full-width 'Switch to this account', or an 'in use' bar on the active account."""
        s, pad, f, a = self.s, self.pad, self.f, self.acct
        h = 38 * s
        box = (pad, y, self.w - pad, y + h)
        if a.active:
            bar = self.shapes.rounded(self.w - 2 * pad, h, 10 * s, t.BRAND_SOFT)
            self.create_image(pad, y, image=bar, anchor="nw")
            label = "Claude Code is using this account"
            lw = f.icon_small.measure(ICON_CHECK) + 7 * s + f.strong.measure(label)
            x = (self.w - lw) / 2
            self.create_text(x, y + h / 2, text=ICON_CHECK, anchor="w", fill=t.BRAND, font=f.icon_small)
            self.create_text(x + f.icon_small.measure(ICON_CHECK) + 7 * s, y + h / 2, text=label,
                             anchor="w", fill=t.BRAND, font=f.strong)
        else:
            canvas_button(self, self.shapes, f, box, tag="switch", label="Switch to this account",
                          icon=ICON_SWITCH, fg="#ffffff", bg="#d65a12", hover="#ee6a1c",
                          radius=10 * s, command=lambda: self.actions.switch(a))
        return y + h

    def _copy(self, items: ButtonItems) -> None:
        self.actions.copy(self.acct.switch_command)
        if items.icon is not None:
            self.itemconfigure(items.icon, text=ICON_CHECK, fill=t.GREEN)
            self.after(COPIED_FEEDBACK_MS, lambda: self._reset_copy(items))

    def _reset_copy(self, items: ButtonItems) -> None:
        if self.winfo_exists() and items.icon is not None:
            self.itemconfigure(items.icon, text=ICON_COPY, fill=t.BLUE)
