"""Compact account row: one slim line per account with small usage meters."""

from __future__ import annotations

import ui_icons as icons
import ui_theme as t
from cswap_data import Window, effective_pct, format_countdown
from ui_card import ICON_MORE, ICON_SWITCH, ICON_WARN, RedrawCanvas, in_use, status_pills
from ui_plan import badge_width, draw_plan_badge
from ui_shapes import put
from ui_widgets import canvas_button, hover_bind

METER_LABELS = {"five_hour": "5h", "seven_day": "7d"}
ROW_HEIGHT = 66
MAX_METERS = 3


class CompactRow(RedrawCanvas):
    kind = "row"

    def draw(self) -> int:
        s, view, a, f = self.s, self.view, self.acct, self.f
        w, h, pad = view.width, int(ROW_HEIGHT * s), 14 * s
        active = in_use(view)
        self.hover_background(w, h, 14 * s, active)
        d = 34 * s
        put(self, pad, (h - d) / 2, self.shapes.circle(d, t.avatar_color(a.email)), tags=("grip",))
        self.create_text(pad + d / 2, h / 2, text=t.initials(a.name), fill=t.AVATAR_TEXT, font=f.strong, tags=("grip",))
        self.bind_grip("grip")
        right = self._draw_buttons(w - pad, h)
        x = pad + d + 11 * s
        self._draw_title(x, right, 21 * s)
        self._draw_meters(x, right, 45 * s)
        return h

    def _draw_buttons(self, right: float, h: float) -> float:
        """Menu, switch and problem controls from the right edge; returns the free x."""
        s, a, view = self.s, self.acct, self.view
        size = 30 * s
        y1 = (h - size) / 2
        canvas_button(self, self.ui, (right - size, y1, right, y1 + size), tag="menu", icon=ICON_MORE,
                      fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_3, tip="More actions",
                      command=lambda: self.open_menu(view.width - 196 * s, h - 6 * s))
        right -= size + 4 * s
        if not in_use(view) and not a.needs_relogin:
            canvas_button(self, self.ui, (right - size, y1, right, y1 + size), tag="switch", icon=ICON_SWITCH,
                          fg=t.BRAND, bg=t.BRAND_SOFT, hover=t.BRAND_HOVER, tip=f"Switch to {a.name}",
                          command=lambda: self.actions.switch(a))
            right -= size + 4 * s
        problem = view.problem
        if problem is not None:
            bad = problem.severity == "bad"
            tip = f"{problem.title} · {problem.action}" if problem.offer_relogin else problem.title
            canvas_button(self, self.ui, (right - size, y1, right, y1 + size), tag="problem", icon=ICON_WARN,
                          fg=t.RED if bad else t.AMBER, bg=t.RED_SOFT if bad else t.AMBER_SOFT,
                          hover=t.RED_HOVER if bad else t.AMBER_SOFT, tip=tip,
                          command=(lambda: self.actions.relogin(a)) if problem.offer_relogin else (lambda: None))
            right -= size + 4 * s
        return right - 4 * s

    def _draw_title(self, x: float, right: float, cy: float) -> None:
        s, f, a = self.s, self.f, self.acct
        chips: list[tuple[str, str, str]] = []
        pills = status_pills(self.view)
        if pills:
            text, fg, bg = pills[0]
            chips.append((text, t.color(fg), t.color(bg)))
        chips_w = sum(f.tiny.measure(text) + 25 * s + 5 * s for text, _fg, _bg in chips)
        if a.plan:
            chips_w += badge_width(self.ui, a.plan) + 5 * s
        name = t.ellipsize(f.strong, a.name, max(40 * s, right - x - chips_w))
        self.create_text(x, cy, text=name, anchor="w", fill=t.TEXT, font=f.strong, tags=("name",))
        hover_bind(self, "name", cursor="xterm", tip=f"{a.email} · double-click to rename")
        self.tag_bind("name", "<Double-Button-1>", lambda _e: self.actions.rename(a))
        cx = x + f.strong.measure(name) + 7 * s
        for text, fg, bg in chips:
            cw = f.tiny.measure(text) + 25 * s
            if cx + cw > right:
                break
            put(self, cx, cy - 8 * s, self.shapes.rounded(cw, 16 * s, 5 * s, bg))
            self.create_text(cx + 11 * s, cy, text=icons.pill_icon(text), fill=fg, font=f.icon_small)
            self.create_text(cx + 19 * s, cy, text=text, anchor="w", fill=fg, font=f.tiny)
            cx += cw + 5 * s
        if a.plan and cx + badge_width(self.ui, a.plan) <= right:
            draw_plan_badge(self, self.ui, cx, cy, a.plan, height=16)

    def _draw_meters(self, x: float, right: float, cy: float) -> None:
        s, f = self.s, self.f
        windows = self.acct.windows[:MAX_METERS]
        if not windows:
            self.create_text(x, cy, text="No usage data yet", anchor="w", fill=t.FAINT, font=f.small)
            return
        slot = (right - x) / len(windows)
        for i, win in enumerate(windows):
            self._meter(x + slot * i, slot - 8 * s, cy, win)

    def _meter(self, x: float, width: float, cy: float, win: Window) -> None:
        s, f = self.s, self.f
        expired = format_countdown(win.resets_at, self.now) == "reset"
        pct = effective_pct(win, self.now)
        is_model = win.kind == "scoped"
        color = t.FAINT if expired else t.usage_color(win.pct, t.VIOLET if is_model else None)
        label = METER_LABELS.get(win.kind, win.label[:5])
        value = "—" if expired and self.acct.stale else f"{pct:.0f}%"
        label_w = f.tiny.measure(label) + 5 * s
        value_w = f.small.measure("100%") + 4 * s
        self.create_text(x, cy, text=label, anchor="w", fill=t.VIOLET if is_model else t.FAINT, font=f.tiny)
        bar_w, bar_h = max(12 * s, width - label_w - value_w), 5 * s
        bx = x + label_w
        put(self, bx, cy - bar_h / 2, self.shapes.rounded(bar_w, bar_h, bar_h / 2, t.TRACK))
        if pct > 0:
            put(self, bx, cy - bar_h / 2,
                self.shapes.rounded(max(bar_h, bar_w * min(pct, 100.0) / 100.0), bar_h, bar_h / 2, color))
        self.create_text(bx + bar_w + 5 * s, cy, text=value, anchor="w", fill=t.TEXT if not expired else t.MUTED,
                         font=f.small)
