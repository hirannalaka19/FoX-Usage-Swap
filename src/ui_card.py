"""One account card: avatar, status, ring gauges, problem banner, switch command.

A card is created once and then redrawn in place (`show`) only when what it
displays changes, so the list never flickers. Rings animate to new values.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import ui_icons as icons
import ui_theme as t
from cswap_data import Account, Problem, Spend, Window, format_clock, format_countdown, format_moment
from ui_details import DetailActions, History, draw_details, draw_info_row
from ui_logos import draw_avatar
from ui_plan import draw_plan_badge
from ui_shapes import hold, put
from ui_widgets import ButtonItems, canvas_button, hover_bind, reset_canvas

ICON_COPY = ""
ICON_CHECK = ""
ICON_MORE = ""
ICON_WARN = ""
ICON_SWITCH = ""
ICON_NOTE = ""
COPIED_FEEDBACK_MS = 1400
RING_FRAMES = 12
RING_FRAME_MS = 20
RING_D, RING_STROKE = 76, 7      # a card's usage ring, logical px
SMALL_RING_D, SMALL_RING_STROKE = 58, 6     # ...when a card shows four of them (two limits)

GAUGE_LABELS = {"five_hour": "5-hour", "seven_day": "7-day"}
NAME_MIN_W = 120                 # room the account name keeps before status tags shrink to icons
PILL_TIPS = {"ACTIVE": "Claude Code is using this account", "MAIN": "Main account for auto-switch",
             "BEST NEXT": "Has the most room left", "PAUSED": "Paused: auto-switch skips it"}


@dataclass(frozen=True)
class CardView:
    """Everything a card shows. Two equal views draw identically, so no redraw is needed."""
    account: Account
    minute: int                      # time bucket: countdown texts change with it
    width: int
    recommended: bool = False
    expanded: bool = False
    note: str = ""
    problem: Problem | None = None
    history: History = ()
    auto_pct: float | None = None    # the level auto-switch leaves the account in use at (its own or the app's)
    main: bool = False               # the main account for auto-switch
    app_level: float = 95.0          # the app's auto-switch level, for accounts without one of their own


@dataclass(frozen=True)
class CardActions:
    copy: Callable[[str], None]
    switch: Callable[[Account], None]
    relogin: Callable[[Account], None]
    rename: Callable[[Account], None]
    toggle_details: Callable[[Account], None]
    menu: Callable[[Account, int, int], None]
    details: DetailActions
    drag_start: Callable[[Account, tk.Event], None]
    drag_move: Callable[[tk.Event], None]
    drag_end: Callable[[tk.Event], None]


class RedrawCanvas(tk.Canvas):
    """Canvas that is redrawn in place and can schedule cancellable timers."""

    def __init__(self, parent: tk.Misc, ui: t.Ui, actions: CardActions) -> None:
        super().__init__(parent, width=10, height=10, bg=t.BG, highlightthickness=0, bd=0)
        self.ui, self.actions = ui, actions
        self.s, self.f, self.shapes = ui.s, ui.fonts, ui.shapes
        self.view: CardView | None = None
        self.now = datetime.now().astimezone()
        self._timers: list[str] = []

    @property
    def acct(self) -> Account:
        return self.view.account

    def later(self, ms: int, fn: Callable[[], None]) -> None:
        def run() -> None:
            if timer in self._timers:
                self._timers.remove(timer)
            fn()
        timer = self.after(ms, run)
        self._timers.append(timer)

    def cancel_timers(self) -> None:
        for timer in self._timers:
            try:
                self.after_cancel(timer)
            except tk.TclError:
                pass
        self._timers = []

    def show(self, view: CardView, now: datetime) -> bool:
        """Draw `view`; returns False when nothing changed."""
        if view == self.view:
            return False
        self.view, self.now = view, now
        self.cancel_timers()
        reset_canvas(self)
        self.configure(width=view.width, height=self.draw())
        return True

    def draw(self) -> int:
        raise NotImplementedError

    def destroy(self) -> None:
        self.cancel_timers()
        super().destroy()

    def hover_background(self, width: float, height: float, radius: float, active: bool) -> None:
        """Card surface whose edge lights up while the pointer is over the card."""
        s = self.s
        edge = t.ACTIVE_EDGE if active else t.EDGE
        line = 1.2 * s if active else s
        normal = self.shapes.rounded(width, height, radius, t.SURFACE, edge, line)
        lit = self.shapes.rounded(width, height, radius, t.SURFACE, t.mix(edge, t.TEXT, 0.35), line)
        item = put(self, 0, 0, normal)
        self.tag_lower(item)
        hold(self, lit)
        # Re-bound on every draw: reset_canvas() drops the commands of earlier bindings.
        self.bind("<Enter>", lambda _e: self.itemconfigure(item, image=lit))
        self.bind("<Leave>", lambda _e: self.itemconfigure(item, image=normal))

    def bind_grip(self, tag: str) -> None:
        """Drag-to-reorder handle."""
        hover_bind(self, tag, cursor="fleur", tip="Drag to reorder")
        self.tag_bind(tag, "<ButtonPress-1>", lambda e: self.actions.drag_start(self.acct, e))
        self.tag_bind(tag, "<B1-Motion>", self.actions.drag_move)
        self.tag_bind(tag, "<ButtonRelease-1>", self.actions.drag_end)

    def open_menu(self, x_offset: float, y_offset: float) -> None:
        self.actions.menu(self.acct, self.winfo_rootx() + int(x_offset), self.winfo_rooty() + int(y_offset))


def status_pills(view: CardView) -> list[tuple[str, str, str]]:
    """(text, fg token, bg token) tags for an account, most important first."""
    a = view.account
    pills: list[tuple[str, str, str]] = []
    if a.active:
        pills.append(("ACTIVE", "BRAND", "BRAND_SOFT"))
    if view.main:
        pills.append(("MAIN", "BLUE", "BLUE_SOFT"))
    if view.recommended:
        pills.append(("BEST NEXT", "GREEN", "GREEN_SOFT"))
    if a.has_fable:
        pills.append(("FABLE", "VIOLET", "VIOLET_SOFT"))
    if a.settings and a.settings.disabled:
        pills.append(("PAUSED", "MUTED", "SURFACE_3"))
    return pills


def in_use(view: CardView) -> bool:
    """Claude Code is on this account right now."""
    return view.account.active


class AccountCard(RedrawCanvas):
    kind = "card"

    def __init__(self, parent: tk.Misc, ui: t.Ui, actions: CardActions) -> None:
        super().__init__(parent, ui, actions)
        self.pad = 18 * ui.s
        self._ring_pct: dict[str, float] = {}     # last value each ring showed (for animation)
        self._frames: dict[int, object] = {}      # current animation frame per ring item

    @property
    def w(self) -> int:
        return self.view.width

    # ----- layout -----
    def draw(self) -> int:
        s, view = self.s, self.view
        self._frames = {}
        y = self._draw_header(16 * s)
        y = self._draw_banner(y)
        y = self._draw_gauges(y)
        if self.acct.spend:
            y = self._draw_spend(y, self.acct.spend)
        y = draw_info_row(self, self.ui, account=self.acct, now=self.now, x1=self.pad, x2=self.w - self.pad,
                          y=y, expanded=view.expanded,
                          on_toggle=lambda: self.actions.toggle_details(self.acct)) + 12 * s
        if view.expanded:
            y = draw_details(self, self.ui, account=self.acct, now=self.now, x1=self.pad,
                             x2=self.w - self.pad, y=y, note=view.note, history=view.history,
                             actions=self.actions.details, app_level=view.app_level) + 12 * s
        y = self._draw_command(y)
        height = int(y + 16 * s)
        active = in_use(view)
        self.hover_background(self.w, height, 16 * s, active)
        return height

    def _draw_header(self, y: float) -> float:
        s, pad, a, f = self.s, self.pad, self.acct, self.f
        d = 40 * s
        draw_avatar(self, self.ui, pad, y, d, "claude", tags=("grip",))
        self.bind_grip("grip")
        menu_x = self.w - pad - 30 * s
        canvas_button(self, self.ui, (menu_x, y + 5 * s, self.w - pad, y + 35 * s), tag="menu",
                      icon=ICON_MORE, fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_3, tip="More actions",
                      command=lambda: self.open_menu(self.w - pad - 180 * s, 56 * s))
        x = pad + d + 12 * s
        tag = f"#{a.number}"
        right = self._draw_pills(menu_x - 6 * s, y, x + min(f.name.measure(a.name), NAME_MIN_W * s)
                                 + f.small.measure(tag) + 20 * s)
        room = right - x - f.small.measure(tag) - 12 * s
        name = t.ellipsize(f.name, a.name, room)
        self.create_text(x, y + 11 * s, text=name, anchor="w", fill=t.TEXT, font=f.name, tags=("name",))
        hover_bind(self, "name", cursor="xterm", tip="Double-click to rename")
        self.tag_bind("name", "<Double-Button-1>", lambda _e: self.actions.rename(self.acct))
        self.create_text(x + f.name.measure(name) + 6 * s, y + 12 * s, text=tag, anchor="w", fill=t.FAINT, font=f.small)
        self._draw_email_line(x, y + 30 * s)
        y += d + 16 * s
        if self.view.note:
            note_x = pad + f.icon_small.measure(ICON_NOTE) + 6 * s
            self.create_text(pad, y - 2 * s, text=ICON_NOTE, anchor="w", fill=t.FAINT, font=f.icon_small)
            self.create_text(note_x, y - 2 * s, anchor="w", fill=t.MUTED, font=f.small,
                             text=t.ellipsize(f.small, self.view.note, self.w - pad - note_x))
            y += 18 * s
        return y

    def _draw_pills(self, right: float, y: float, keep_left: float) -> float:
        """Status tags from the right edge. A tag that would squeeze the name shrinks to its icon."""
        s, f = self.s, self.f
        for i, (text, fg, bg) in enumerate(status_pills(self.view)):
            full = f.tiny.measure(text) + 31 * s
            icon_only = right - full < keep_left
            pw = 22 * s if icon_only else full
            tag = f"pill{i}"
            put(self, right - pw, y + 2 * s, self.shapes.rounded(pw, 20 * s, 10 * s, t.color(bg)), tags=(tag,))
            icon_x = right - pw / 2 if icon_only else right - pw + 14 * s
            self.create_text(icon_x, y + 12 * s, text=icons.pill_icon(text), fill=t.color(fg), font=f.icon_small,
                             tags=(tag,))
            if icon_only:
                hover_bind(self, tag, tip=PILL_TIPS.get(text, f"Has a {text.title()} limit"), cursor="arrow")
            else:
                self.create_text(right - pw + 23 * s, y + 12 * s, text=text, anchor="w", fill=t.color(fg),
                                 font=f.tiny, tags=(tag,))
            right -= pw + 5 * s
        return right

    def _draw_email_line(self, x: float, cy: float) -> None:
        s, f, a = self.s, self.f, self.acct
        if a.plan:
            x += draw_plan_badge(self, self.ui, x, cy, a.plan) + 7 * s
        email = t.ellipsize(f.body, a.email, self.w - x - self.pad)
        self.create_text(x, cy, text=email, anchor="w", fill=t.MUTED, font=f.body)

    # ----- problem banner -----
    def _draw_banner(self, y: float) -> float:
        s, pad, f = self.s, self.pad, self.f
        problem = self.view.problem
        if problem is None:
            return y
        bad = problem.severity == "bad"
        tint, color = (t.RED_SOFT, t.RED) if bad else (t.AMBER_SOFT, t.AMBER)
        h = 48 * s
        put(self, pad, y, self.shapes.rounded(self.w - 2 * pad, h, 10 * s, tint))
        self.create_text(pad + 18 * s, y + h / 2, text=ICON_WARN, fill=color, font=f.icon)
        right = self.w - pad - 8 * s
        if problem.offer_relogin:
            bw = f.strong.measure(problem.action) + 30 * s
            bg, hover = (t.DANGER_SOLID, t.DANGER_SOLID_HOVER) if bad else (t.WARN_SOLID, t.WARN_SOLID_HOVER)
            canvas_button(self, self.ui, (right - bw, y + 9 * s, right, y + h - 9 * s), tag="relogin",
                          label=problem.action, fg=t.ON_SOLID, bg=bg, hover=hover, radius=7 * s,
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

    def _gauge(self, cx: float, y: float, win: Window, *, key: str | None = None, auto: bool = True,
               small: bool = False) -> None:
        """One usage ring with its label, countdown and hint. `key`: what the ring stands for, when a
        card has two of a kind. `auto`: auto-switch goes by this ring. `small`: one of four in a row."""
        s, f = self.s, self.f
        countdown = format_countdown(win.resets_at, self.now)
        expired = countdown == "reset"
        is_model = win.kind == "scoped"
        color = t.FAINT if expired else t.usage_color(win.pct, t.VIOLET if is_model else None)
        marker = None if expired or win.expected_pct is None else win.expected_pct
        marker_color = t.MUTED
        if auto and win.kind == "five_hour" and self.view.auto_pct is not None:
            marker, marker_color = self.view.auto_pct, t.BRAND     # where auto-switch kicks in
        d = (SMALL_RING_D if small else RING_D) * s
        stroke = (SMALL_RING_STROKE if small else RING_STROKE) * s
        target = 0.0 if expired else win.pct
        key = key or f"{win.kind}:{win.label}"
        start = self._ring_pct.get(key, 0.0)
        self._ring_pct[key] = target
        animate = abs(target - start) >= 1.0
        ring = self.shapes.ring(d, stroke, start if animate else target, color, t.TRACK, marker, marker_color,
                                cache=not animate)
        item = put(self, cx - d / 2, y, ring)
        if animate:
            self._animate_ring(item, (d, stroke), start, target, color, marker, marker_color, 1)
        pct_text = f"{win.pct:.0f}%" if not expired else ("—" if self.acct.stale else "0%")
        self.create_text(cx, y + d / 2, text=pct_text, fill=t.TEXT if not expired else t.MUTED,
                         font=f.strong if small else f.gauge)
        ly = y + d + (12 if small else 14) * s
        gap1, gap2 = ((15, 29) if small else (17, 33))
        label = GAUGE_LABELS.get(win.kind, win.label)
        self.create_text(cx, ly, text=label, fill=t.VIOLET if is_model else t.TEXT, font=f.strong)
        if expired:
            line1, line2, hint_color = "Reset", f"at {format_clock(win.resets_at, self.now)}", t.FAINT
        else:
            line1 = f"in {countdown}" if countdown else "reset unknown"
            line2, hint_color = self._hint(win)
        self.create_text(cx, ly + gap1 * s, text=line1, fill=t.MUTED, font=f.small)
        self.create_text(cx, ly + gap2 * s, text=line2, fill=hint_color, font=f.small)

    def _animate_ring(self, item: int, size: tuple[float, float], start: float, target: float, color: str,
                      marker: float | None, marker_color: str, step: int) -> None:
        eased = 1 - (1 - step / RING_FRAMES) ** 3
        last = step >= RING_FRAMES
        pct = target if last else start + (target - start) * eased
        frame = self.shapes.ring(*size, pct, color, t.TRACK, marker, marker_color, cache=last)
        self._frames[item] = frame
        self.itemconfigure(item, image=frame)
        if not last:
            self.later(RING_FRAME_MS, lambda: self._animate_ring(
                item, size, start, target, color, marker, marker_color, step + 1))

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
        put(self, pad, y, self.shapes.rounded(track_w, h, h / 2, t.TRACK))
        if spend.pct > 0:
            fill_w = max(h, track_w * max(0.0, min(spend.pct, 100.0)) / 100.0)
            put(self, pad, y, self.shapes.rounded(fill_w, h, h / 2, t.usage_color(spend.pct, t.BLUE)))
        return y + 22 * s

    # ----- switch command -----
    def _draw_command(self, y: float) -> float:
        s, pad, f, a = self.s, self.pad, self.f, self.acct
        h = 40 * s
        put(self, pad, y, self.shapes.rounded(self.w - 2 * pad, h, 10 * s, t.BG, t.EDGE, s))
        right = self.w - pad - 5 * s
        cw = 34 * s
        copy = canvas_button(self, self.ui, (right - cw, y + 5 * s, right, y + h - 5 * s), tag="copy",
                             icon=ICON_COPY, fg=t.BLUE, bg=t.BLUE_SOFT, hover=t.BLUE_HOVER, radius=7 * s,
                             tip="Copy the switch command", command=lambda: self._copy(copy))
        self.create_text(pad + 14 * s, y + h / 2, text="›", anchor="w", fill=t.BRAND, font=f.mono)
        room = right - cw - pad - 34 * s
        cmd = t.ellipsize(f.mono, a.switch_command, room)
        self.create_text(pad + 28 * s, y + h / 2, text=cmd, anchor="w", fill=t.TEXT, font=f.mono, tags=("cmd",))
        self.tag_bind("cmd", "<Double-Button-1>", lambda _e: self._copy(copy))
        return self._draw_switch_row(y + h + 8 * s)

    def _draw_switch_row(self, y: float) -> float:
        """Switch button, or a bar saying why switching is not offered."""
        s, pad, a, view = self.s, self.pad, self.acct, self.view
        h = 38 * s
        if in_use(view):
            text = (f"In use · auto-switch at {view.auto_pct:g}% of 5-hour" if view.auto_pct is not None
                    else "Claude Code is using this account")
            self._status_bar(y, h, text, t.BRAND, t.BRAND_SOFT, ICON_CHECK)
        elif a.needs_relogin:
            self._status_bar(y, h, "Re-login before switching to it", t.MUTED, t.SURFACE_2, None)
        else:
            canvas_button(self, self.ui, (pad, y, self.w - pad, y + h), tag="switch",
                          label="Switch to this account", icon=ICON_SWITCH, fg=t.ON_SOLID,
                          bg=t.BRAND_SOLID, hover=t.BRAND_SOLID_HOVER, radius=10 * s,
                          command=lambda: self.actions.switch(a))
        return y + h

    def _status_bar(self, y: float, h: float, text: str, fg: str, bg: str, icon: str | None) -> None:
        s, pad, f = self.s, self.pad, self.f
        put(self, pad, y, self.shapes.rounded(self.w - 2 * pad, h, 10 * s, bg))
        icon_w = f.icon_small.measure(icon) + 7 * s if icon else 0
        x = (self.w - icon_w - f.strong.measure(text)) / 2
        if icon:
            self.create_text(x, y + h / 2, text=icon, anchor="w", fill=fg, font=f.icon_small)
        self.create_text(x + icon_w, y + h / 2, text=text, anchor="w", fill=fg, font=f.strong)

    def _copy(self, items: ButtonItems) -> None:
        self.actions.copy(self.acct.switch_command)
        if items.icon is not None:
            self.itemconfigure(items.icon, text=ICON_CHECK, fill=t.GREEN)
            self.later(COPIED_FEEDBACK_MS, lambda: self.itemconfigure(items.icon, text=ICON_COPY, fill=t.BLUE))
