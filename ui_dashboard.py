"""Dashboard window: the account in use, its usage history, and all accounts at a glance.

One wide window with a sidebar and five cards, redrawn on a single canvas
whenever its model changes.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from PIL import Image, ImageTk

import monitors
import ui_charts as charts
import ui_icons as icons
import ui_theme as t
from cswap_data import Account, Window, effective_pct, format_countdown, format_until, headroom
from resources import resource_path
from ui_plan import draw_plan_text
from ui_shapes import hold, put
from ui_widgets import canvas_button, draw_segmented, hover_bind, reset_canvas
from window_manager import frame_allowance, window_rect

W, H = 1180, 736
SIDEBAR_W = 212
MAX_TIMELINE_ROWS = 5
WINDOW_NAMES = {"five_hour": "5-hour", "seven_day": "7-day"}
SERIES_TOKENS = {"five_hour": "VIOLET", "seven_day": "GREEN", "scoped": "PINK"}

ICON_DASH = ""
ICON_LIST = ""
ICON_AUTO = ""
ICON_REFRESH = ""
ICON_SETTINGS = ""
ICON_FILE = ""


@dataclass(frozen=True)
class DashModel:
    active: Account | None
    accounts: tuple[Account, ...]
    best: Account | None
    minute: int                      # time bucket, so countdowns refresh
    status: str
    auto_on: bool
    auto_text: str
    series: tuple[tuple[str, str, tuple[tuple[float, float], ...]], ...]   # (kind, label, points)
    range_days: int
    theme: str


@dataclass(frozen=True)
class DashActions:
    show_list: Callable[[], None]
    open_settings: Callable[[], None]
    refresh: Callable[[], None]
    toggle_auto: Callable[[], None]
    switch: Callable[[Account], None]
    set_range: Callable[[int], None]
    export_history: Callable[[], None]
    closed: Callable[[], None]


def window_name(window: Window) -> str:
    return WINDOW_NAMES.get(window.kind, window.label)


class Dashboard(tk.Toplevel):
    def __init__(self, root: tk.Misc, ui: t.Ui, actions: DashActions) -> None:
        super().__init__(root)
        self.withdraw()
        self.ui, self.actions = ui, actions
        self.s, self.f, self.shapes = ui.s, ui.fonts, ui.shapes
        self.model: DashModel | None = None
        self.now = datetime.now().astimezone()
        self.title(f"{t.APP_NAME} · Dashboard")
        self.configure(bg=t.BG)
        self.resizable(False, False)
        icon = resource_path("fox_cswap.ico")
        if icon.exists():
            self.iconbitmap(default=str(icon))
        self.w, self.h = int(W * self.s), int(H * self.s)
        self.canvas = tk.Canvas(self, width=self.w, height=self.h, bg=t.BG, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.logo = self._load_logo()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.bind("<F5>", lambda _e: self.actions.refresh())
        self._place()
        self.deiconify()
        self.update_idletasks()
        t.style_titlebar(self)

    def _load_logo(self) -> ImageTk.PhotoImage | None:
        path = resource_path("fox_cswap.png")
        if not path.exists():
            return None
        size = int(46 * self.s)
        return ImageTk.PhotoImage(Image.open(path).resize((size, size), Image.LANCZOS), master=self)

    def _place(self) -> None:
        """Centre on the monitor the main window is on."""
        spot = monitors.place_centered(monitors.list_monitors(), window_rect(self.master), self.w,
                                       self.h + frame_allowance(self.s))
        if spot is not None:
            self.geometry(f"+{spot[0]}+{spot[1]}")

    def _close(self) -> None:
        self.actions.closed()
        self.destroy()

    # ----- drawing -----
    def show(self, model: DashModel, now: datetime) -> bool:
        if model == self.model:
            return False
        self.model, self.now = model, now
        c = self.canvas
        reset_canvas(c)
        c.configure(bg=t.BG)
        self._glows()
        self._sidebar()
        x0, right = (SIDEBAR_W + 26) * self.s, self.w - 26 * self.s
        self._header(x0, right)
        if not model.accounts:
            self._empty(x0, right)
            return True
        top, gap = 96 * self.s, 20 * self.s
        row1_h, row2_h = 292 * self.s, 302 * self.s
        info_w = 300 * self.s
        self._info_card(x0, top, info_w, row1_h)
        self._history_card(x0 + info_w + gap, top, right - x0 - info_w - gap, row1_h)
        y2 = top + row1_h + gap
        third = (right - x0 - 2 * gap) / 3
        self._limits_card(x0, y2, third, row2_h)
        self._room_card(x0 + third + gap, y2, third, row2_h)
        self._resets_card(x0 + 2 * (third + gap), y2, third, row2_h)
        return True

    def _glows(self) -> None:
        """Soft neon light behind the cards (cyan top-left, pink bottom-right)."""
        s, c = self.s, self.canvas
        alpha = 85 if self.model.theme == "dark" else 45
        left = (SIDEBAR_W - 60) * s
        put(c, left, -90 * s, charts.glow(self.shapes, 520 * s, 380 * s, t.CYAN, 70 * s, alpha))
        put(c, self.w - 470 * s, self.h - 300 * s, charts.glow(self.shapes, 520 * s, 380 * s, t.PINK, 70 * s, alpha))

    def _card(self, x: float, y: float, w: float, h: float, title: str, fill: str | None = None,
              icon: str = "") -> None:
        s, c = self.s, self.canvas
        put(c, x, y, self.shapes.rounded(w, h, 18 * s, fill or t.SURFACE, None if fill else t.EDGE, s))
        if not title:
            return
        tx = x + 24 * s
        if icon:
            c.create_text(tx + 8 * s, y + 30 * s, text=icon, font=self.f.icon, fill=t.HI_MUTED if fill else t.BRAND)
            tx += 24 * s
        c.create_text(tx, y + 30 * s, text=title, anchor="w", font=self.f.title, fill=t.HI_TEXT if fill else t.TEXT)

    def _sidebar(self) -> None:
        s, c, f, m = self.s, self.canvas, self.f, self.model
        sw = SIDEBAR_W * s
        c.create_rectangle(0, 0, sw, self.h, fill=t.SIDEBAR, outline="")
        if self.logo:
            c.create_image(sw / 2, 52 * s, image=self.logo)
        c.create_text(sw / 2, 96 * s, text="FoX Usage Swap", fill=t.TEXT, font=f.title)
        items = [
            ("dash", ICON_DASH, "Dashboard", None, None),
            ("list", ICON_LIST, "Accounts", self.actions.show_list, "Open the account list"),
            ("auto", ICON_AUTO, "Auto-switch", self.actions.toggle_auto,
             "Click to turn auto-switch off" if m.auto_on else "Click to turn auto-switch on"),
            ("refresh", ICON_REFRESH, "Refresh", self.actions.refresh, "Refresh now (F5)"),
            ("settings", ICON_SETTINGS, "Settings", self.actions.open_settings, None),
        ]
        y, row_h, pad = 140 * s, 44 * s, 20 * s
        for tag, icon, label, command, tip in items:
            selected = command is None
            fg = t.HI_TEXT if selected else t.TEXT
            normal = self.shapes.rounded(sw - 2 * pad, 36 * s, 10 * s, t.HI_BG if selected else t.SIDEBAR)
            item = put(c, pad, y, normal, tags=(tag,))
            c.create_text(pad + 20 * s, y + 18 * s, text=icon, fill=fg, font=f.icon, tags=(tag,))
            c.create_text(pad + 42 * s, y + 18 * s, text=label, anchor="w", fill=fg, font=f.name, tags=(tag,))
            if tag == "auto":
                badge = "ON" if m.auto_on else "OFF"
                bw = f.tiny.measure(badge) + 14 * s
                bx = sw - pad - bw - 8 * s
                put(c, bx, y + 9 * s, self.shapes.rounded(bw, 18 * s, 9 * s, t.GREEN_SOFT if m.auto_on else t.SURFACE_3),
                    tags=(tag,))
                c.create_text(bx + bw / 2, y + 18 * s, text=badge, fill=t.GREEN if m.auto_on else t.MUTED,
                              font=f.tiny, tags=(tag,))
            if command is not None:
                lit = hold(c, self.shapes.rounded(sw - 2 * pad, 36 * s, 10 * s, t.SIDEBAR_HI))
                hover_bind(c, tag, tip=tip,
                           on_enter=lambda i=item, img=lit: c.itemconfigure(i, image=img),
                           on_leave=lambda i=item, img=normal: c.itemconfigure(i, image=img))
                c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, cmd=command: cmd())
            y += row_h
        active = m.active
        if active is not None:
            d = 58 * s
            cy = self.h - 96 * s
            put(c, sw / 2 - d / 2, cy - d / 2, self.shapes.circle(d, t.avatar_color(active.email)))
            c.create_text(sw / 2, cy, text=t.initials(active.name), fill=t.AVATAR_TEXT, font=f.title)
            c.create_text(sw / 2, cy + 46 * s, text=t.ellipsize(f.name, active.name, sw - 24 * s), fill=t.TEXT, font=f.name)
            draw_plan_text(c, self.ui, sw / 2, cy + 66 * s, active.plan, color=t.MUTED, font=f.small,
                           anchor="center", fallback="in use")

    def _header(self, x0: float, right: float) -> None:
        s, c, f, m = self.s, self.canvas, self.f, self.model
        c.create_text(x0, 40 * s, text="Dashboard", anchor="w", fill=t.TEXT, font=f.big)
        c.create_text(x0, 68 * s, text=f"{m.status} · {m.auto_text}", anchor="w", fill=t.FAINT, font=f.small)
        if m.best is not None:
            label = f"Switch to best · {m.best.name}"
            bw = f.strong.measure(label) + 52 * s
            canvas_button(c, self.ui, (right - bw, 26 * s, right, 62 * s), tag="best", label=label, icon=ICON_AUTO,
                          fg=t.ON_SOLID, bg=t.BRAND_SOLID, hover=t.BRAND_SOLID_HOVER, radius=10 * s,
                          command=lambda: self.actions.switch(m.best), tip="The account with the most room left")

    def _empty(self, x0: float, right: float) -> None:
        s = self.s
        self._card(x0, 96 * s, right - x0, 160 * s, "No accounts yet")
        self.canvas.create_text(x0 + 24 * s, 96 * s + 70 * s, anchor="w", fill=t.MUTED, font=self.f.body,
                                text="Open the account list and press + to add your first Claude account.")

    # ----- row 1 -----
    def _info_card(self, x: float, y: float, w: float, h: float) -> None:
        s, c, f, a = self.s, self.canvas, self.f, self.model.active
        self._card(x, y, w, h, "", fill=t.HI_BG)
        title = "Account in use"
        tw = f.title.measure(title)
        c.create_text(x + w / 2 - tw / 2 - 14 * s, y + 34 * s, text=icons.PERSON, fill=t.HI_MUTED, font=f.icon)
        c.create_text(x + w / 2 + 10 * s, y + 34 * s, text=title, fill=t.HI_TEXT, font=f.title)
        if a is None:
            c.create_text(x + w / 2, y + h / 2, text="Claude Code is not signed in\nto a managed account.",
                          fill=t.HI_MUTED, font=f.body, justify="center")
            return
        expiry, _severity = format_until(a.login_expires_at, self.now)
        rows = [("Name", a.name), ("Plan", None), ("Email", a.email),
                ("Login", expiry.replace("Login expires ", "").replace("Login ", "") or "—")]
        ry = y + 78 * s
        for label, value in rows:
            c.create_text(x + 26 * s, ry, text=label, anchor="w", fill=t.HI_MUTED, font=f.small)
            if value is None:
                draw_plan_text(c, self.ui, x + 96 * s, ry, a.plan, color=t.HI_TEXT, font=f.body)
            else:
                c.create_text(x + 96 * s, ry, text=t.ellipsize(f.body, value, w - 122 * s), anchor="w",
                              fill=t.HI_TEXT, font=f.body)
            ry += 34 * s
        windows = [win for win in a.windows if win.kind != "scoped"][:2]
        base = y + h - 46 * s
        slot = (w - 40 * s) / max(1, len(windows))
        for i, win in enumerate(windows):
            cx = x + 20 * s + slot * (i + 0.5)
            pct = effective_pct(win, self.now)
            color = t.usage_color(pct, t.GREEN if i == 0 else t.PINK)
            d = 52 * s
            put(c, cx - slot / 2 + 8 * s, base - d / 2, self.shapes.ring(d, 5 * s, pct, color, t.HI_TRACK))
            tx = cx - slot / 2 + d + 18 * s
            c.create_text(tx, base - 9 * s, text=f"{pct:.0f}%", anchor="w", fill=t.HI_TEXT, font=f.gauge)
            c.create_text(tx, base + 12 * s, text=window_name(win), anchor="w", fill=t.HI_MUTED, font=f.small)

    def _history_card(self, x: float, y: float, w: float, h: float) -> None:
        s, c, f, m = self.s, self.canvas, self.f, self.model
        self._card(x, y, w, h, f"Usage, last {m.range_days} days", icon=icons.CHART)
        right = x + w - 24 * s
        draw_segmented(c, self.ui, right, y + 30 * s, [(7, "7 days"), (30, "30 days")], m.range_days,
                       tag="range", command=self.actions.set_range)
        canvas_button(c, self.ui, (right - 210 * s, y + 16 * s, right - 178 * s, y + 44 * s), tag="export",
                      icon=ICON_FILE, fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_3, command=self.actions.export_history,
                      tip="Save the usage history as a spreadsheet (CSV)")
        chart_x, chart_y = x + 64 * s, y + 62 * s
        chart_w, chart_h = w - 88 * s, h - 110 * s
        series = tuple((points, t.color(SERIES_TOKENS.get(kind, "PINK")), kind == "five_hour")
                       for kind, _label, points in m.series if len(points) >= 2)
        pad = 3 * s
        for level in (0, 25, 50, 75, 100):
            ly = chart_y + pad + (chart_h - 2 * pad) * (1 - level / 100)
            c.create_text(chart_x - 10 * s, ly, text=f"{level}%", anchor="e", fill=t.FAINT, font=f.small)
        put(c, chart_x, chart_y, charts.area_chart(self.shapes, chart_w, chart_h, series, t.EDGE, 2.0 * s))
        if not series:
            c.create_text(chart_x + chart_w / 2, chart_y + chart_h / 2, fill=t.FAINT, font=f.body,
                          text="The chart fills in as the app keeps running.")
        ticks = 7 if m.range_days == 7 else 6
        for i in range(ticks + 1):
            when = self.now - timedelta(days=m.range_days * (1 - i / ticks))
            label = "now" if i == ticks else (when.strftime("%a") if m.range_days == 7 else f"{when.strftime('%b')} {when.day}")
            c.create_text(chart_x + chart_w * i / ticks, chart_y + chart_h + 16 * s, text=label, fill=t.FAINT,
                          font=f.small, anchor="e" if i == ticks else "center")
        lx = x + 26 * s
        for kind, label, points in m.series:
            if len(points) < 2:
                continue
            color = t.color(SERIES_TOKENS.get(kind, "PINK"))
            put(c, lx, y + h - 20 * s, self.shapes.circle(8 * s, color))
            name = f"{WINDOW_NAMES.get(kind, label)} (peaks)"
            c.create_text(lx + 14 * s, y + h - 16 * s, text=name, anchor="w", fill=t.MUTED, font=f.small)
            lx += f.small.measure(name) + 34 * s

    # ----- row 2 -----
    def _limits_card(self, x: float, y: float, w: float, h: float) -> None:
        s, c, f, a = self.s, self.canvas, self.f, self.model.active
        self._card(x, y, w, h, "Limits now", icon=icons.GAUGE)
        if a is None or not a.windows:
            c.create_text(x + w / 2, y + h / 2, text="No usage data yet", fill=t.FAINT, font=f.body)
            return
        windows = a.windows[:3]
        d, thick, step = 126 * s, 10 * s, 15 * s
        cx, cy = x + 24 * s + d / 2, y + 82 * s + d / 2
        for i, win in enumerate(windows):
            size = d - 2 * step * i
            pct = effective_pct(win, self.now)
            color = t.usage_color(pct, t.color(SERIES_TOKENS.get(win.kind, "PINK")))
            put(c, cx - size / 2, cy - size / 2, self.shapes.ring(size, thick, pct, color, t.TRACK))
        first = effective_pct(windows[0], self.now)
        c.create_text(cx, cy - 6 * s, text=f"{first:.0f}%", fill=t.TEXT, font=f.gauge)
        c.create_text(cx, cy + 14 * s, text=window_name(windows[0]), fill=t.MUTED, font=f.tiny)
        lx, ly = cx + d / 2 + 18 * s, y + 84 * s
        for win in windows:
            pct = effective_pct(win, self.now)
            color = t.usage_color(pct, t.color(SERIES_TOKENS.get(win.kind, "PINK")))
            put(c, lx, ly - 4 * s, self.shapes.circle(9 * s, color))
            c.create_text(lx + 16 * s, ly, text=window_name(win), anchor="w", fill=t.MUTED, font=f.small)
            c.create_text(lx + 16 * s, ly + 19 * s, text=f"{pct:.0f}% used", anchor="w", fill=t.TEXT, font=f.strong)
            countdown = format_countdown(win.resets_at, self.now)
            reset = "has reset" if countdown == "reset" else f"resets in {countdown}" if countdown else ""
            c.create_text(lx + 16 * s, ly + 36 * s, text=reset, anchor="w", fill=t.FAINT, font=f.small)
            ly += 62 * s

    def _room_card(self, x: float, y: float, w: float, h: float) -> None:
        s, c, f, m = self.s, self.canvas, self.f, self.model
        self._card(x, y, w, h, "Room left", icon=icons.PIE)
        rooms = [(a, headroom(a, self.now)) for a in m.accounts]
        if len(rooms) < 3:
            self._room_bars(x, y, w, rooms)
            return
        rooms = rooms[:8]
        size = 150 * s
        cx, cy = x + w / 2, y + 70 * s + size / 2 + 12 * s
        values = tuple((room or 0.0) / 100 for _a, room in rooms)
        put(c, cx - size / 2, cy - size / 2, charts.radar(self.shapes, size, values, t.PINK, t.SURFACE_3))
        for (acct, room), (px, py) in zip(rooms, charts.radar_points(tuple(1.0 for _ in rooms), cx, cy, size / 2 + 26 * s)):
            anchor = "center" if abs(px - cx) < 4 * s else ("w" if px > cx else "e")
            px += 0 if anchor == "center" else (-12 * s if anchor == "w" else 12 * s)
            name = t.ellipsize(f.small, acct.name, 96 * s)
            c.create_text(px, py - 8 * s, text=name, anchor=anchor, font=f.small,
                          fill=t.TEXT if acct.active else t.MUTED)
            value = "unknown" if room is None else f"{room:.0f}% left"
            c.create_text(px, py + 9 * s, text=value, anchor=anchor, font=f.strong,
                          fill=t.FAINT if room is None else t.usage_color(100 - room))

    def _room_bars(self, x: float, y: float, w: float, rooms: list) -> None:
        s, c, f = self.s, self.canvas, self.f
        ry = y + 84 * s
        for acct, room in rooms:
            c.create_text(x + 24 * s, ry, text=t.ellipsize(f.body, acct.name, w * 0.55), anchor="w", fill=t.TEXT, font=f.body)
            value = "unknown" if room is None else f"{room:.0f}% left"
            c.create_text(x + w - 24 * s, ry, text=value, anchor="e", fill=t.MUTED, font=f.strong)
            track_w, bar_h = w - 48 * s, 8 * s
            put(c, x + 24 * s, ry + 16 * s, self.shapes.rounded(track_w, bar_h, bar_h / 2, t.TRACK))
            if room:
                put(c, x + 24 * s, ry + 16 * s, self.shapes.rounded(max(bar_h, track_w * room / 100), bar_h, bar_h / 2,
                                                                  t.usage_color(100 - room)))
            ry += 62 * s

    def _resets_card(self, x: float, y: float, w: float, h: float) -> None:
        s, c, f, m = self.s, self.canvas, self.f, self.model
        self._card(x, y, w, h, "Next resets", icon=icons.CLOCK)
        label_w = 78 * s
        x1, x2 = x + 24 * s + label_w, x + w - 30 * s
        span = timedelta(days=7)
        rows = list(m.accounts)[:MAX_TIMELINE_ROWS]
        ry, row_h = y + 78 * s, 38 * s
        for acct in rows:
            c.create_text(x + 24 * s, ry, text=t.ellipsize(f.small, acct.name, label_w - 8 * s), anchor="w",
                          fill=t.TEXT if acct.active else t.MUTED, font=f.small)
            c.create_line(x1, ry, x2, ry, fill=t.EDGE)
            for win in acct.windows:
                if win.resets_at is None or win.kind == "scoped" or not self.now < win.resets_at <= self.now + span:
                    continue
                frac = (win.resets_at - self.now) / span
                px = x1 + (x2 - x1) * frac
                color = t.color(SERIES_TOKENS[win.kind])
                if win.kind == "five_hour":
                    put(c, px - 5 * s, ry - 5 * s, self.shapes.circle(10 * s, color))
                    continue
                text = win.resets_at.astimezone().strftime("%a %H:%M")
                pw = f.tiny.measure(text) + 16 * s
                left = min(max(x1, px - pw / 2), x2 - pw)
                put(c, left, ry - 10 * s, self.shapes.rounded(pw, 20 * s, 6 * s, color))
                c.create_text(left + pw / 2, ry, text=text, fill=t.AVATAR_TEXT, font=f.tiny)
            ry += row_h
        axis_y = y + h - 26 * s
        for day in (0, 2, 4, 6):
            px = x1 + (x2 - x1) * day / 7
            label = "now" if day == 0 else (self.now + timedelta(days=day)).strftime("%a")
            c.create_line(px, axis_y - 16 * s, px, axis_y - 11 * s, fill=t.EDGE)
            c.create_text(px, axis_y, text=label, fill=t.FAINT, font=f.small)
        lx, legend_y = x + w - 24 * s, y + 31 * s
        for kind in ("seven_day", "five_hour"):
            name = WINDOW_NAMES[kind]
            c.create_text(lx, legend_y, text=name, anchor="e", fill=t.FAINT, font=f.small)
            lx -= f.small.measure(name) + 14 * s
            put(c, lx, legend_y - 4 * s, self.shapes.circle(8 * s, t.color(SERIES_TOKENS[kind])))
            lx -= 14 * s
