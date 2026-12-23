"""Other places the usage shows up (mixed into the app class).

The tray icon, the progress bar on the taskbar button, the floating bubble
and the account strip on the second monitor. All of them follow the account
Claude Code is using and are refreshed together after every render. The strip
and the tray tooltip also show the Gemini account Antigravity is using.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from datetime import datetime, timezone

import auto_rule
import system_integration as sysint
import ui_icons as icons
import ui_theme as t
from antigravity_data import WATCH_ANY, AgState, watched_windows
from cswap_data import effective_pct, recommend
from tray import TrayAccount, TrayState
from ui_bubble import Bubble, BubbleView
from ui_taskbar import Part, StripView, TaskbarStrip
from ui_widgets import MenuItem, PopupMenu

GAUGE_LABELS = {"five_hour": "5h", "seven_day": "7d"}
CLAUDE_WHERE = "VSCode · Claude Code"
MAX_STRIP_PARTS = 3                  # limits shown on the taskbar: 5-hour, 7-day and one model


def gemini_strip_view(state: AgState | None, now: datetime, watch: str = WATCH_ANY) -> StripView | None:
    """The Gemini account Antigravity is using, for the strip; None when no Antigravity program is signed in.
    `watch`: which of the account's limits the numbers are of (see antigravity_data.watched_windows)."""
    host = state.current_host() if state is not None else None
    if host is None or not host.email:
        return None
    where = f"Antigravity {host.short}" + (" · open" if host.running else "")
    acct = state.in_use()
    if acct is None:
        return StripView(host.email, None, (), "not in FoX's list yet", kind="gemini", where=where, email=host.email)
    plan = acct.plan.label if acct.plan is not None else ""
    look = {"kind": "gemini", "where": where, "plan_kind": acct.plan.kind if acct.plan is not None else "",
            "email": acct.email}
    if acct.blocked:
        return StripView(acct.name, None, (), "blocked", plan, **look)
    windows = watched_windows(acct, watch)
    if not windows:
        return StripView(acct.name, None, (), "usage not readable", plan, **look)
    used = [effective_pct(w, now) for w in windows]
    parts = tuple(Part(GAUGE_LABELS.get(w.kind, w.label), f"{pct:.0f}%", t.usage_status(pct), pct)
                  for w, pct in zip(windows[:MAX_STRIP_PARTS], used))
    return StripView(acct.name, float(round(max(used))), parts, "", plan, **look)


def gemini_tooltip(view: StripView | None) -> str:
    """One tooltip line for the Gemini account in use; empty when there is none."""
    if view is None:
        return ""
    detail = view.note or " · ".join(f"{p.label} {p.value}" for p in view.parts)
    return f"\nGemini: {view.name}" + (f" · {detail}" if detail else "")


class SurfacesMixin:
    """Expects the app to provide: root, ui, services, settings, snapshot, history, tray, has_tray,
    status, pinned, and the other mixins' helpers."""

    def _start_surfaces(self) -> None:
        self.taskbar = sysint.TaskbarProgress() if self.services.system_features else None
        self.bubble: Bubble | None = None
        self.strip: TaskbarStrip | None = None
        for sequence in ("<Map>", "<Unmap>"):                     # the strip stands in for a hidden window
            self.root.bind(sequence, self._on_window_shown_or_hidden, add="+")
        if self.settings.bubble:
            self._open_bubble()
        if self.settings.strip != "off":
            self._open_strip()

    def _stop_surfaces(self) -> None:
        for window in (self.bubble, self.strip):
            if window is not None and window.winfo_exists():
                window.destroy()
        self.bubble = self.strip = None

    def _rebuild_surfaces(self) -> None:
        """Theme or size changed: recreate the bubble and the taskbar strip with the new look."""
        self._stop_surfaces()
        if self.settings.bubble:
            self._open_bubble()
        if self.settings.strip != "off":
            self._open_strip()

    def _surface_open(self) -> bool:
        """Something outside the main window is showing live numbers."""
        return self.bubble is not None or self.strip is not None

    # ----- the figure everything shows -----
    def _gauge(self, now: datetime) -> tuple[float | None, str]:
        """(percent used, "5h" / "7d") of the limit that gates the account in use."""
        active = self._active_account()
        window = auto_rule.gate(active) if active is not None else None
        if active is None or window is None or active.status != "ok":
            return None, "5h"
        return effective_pct(window, now), GAUGE_LABELS.get(window.kind, window.label)

    def _update_surfaces(self) -> None:
        now = datetime.now(timezone.utc)
        self._update_tray(now)
        self._update_taskbar(now)
        self._update_bubble(now)
        self._update_strip(now)

    # ----- tray -----
    def _tray_status(self, now: datetime) -> tuple[str, str]:
        """(tooltip, status dot) for the account Claude Code is using, then the Gemini one."""
        tooltip, status = self._claude_tray_status(now)
        gemini = gemini_strip_view(self.antigravity, now, self.settings.ag_auto_limit)
        return tooltip + gemini_tooltip(gemini), status

    def _claude_tray_status(self, now: datetime) -> tuple[str, str]:
        active = self._active_account()
        if active is None:
            return t.APP_NAME, "idle"
        parts = [f"{w.label} {effective_pct(w, now):.0f}%" for w in active.windows]
        tooltip = f"{self._with_plan(active)}\n" + (" · ".join(parts) or "no usage data")
        if active.needs_relogin:
            return tooltip, "bad"
        worst = max((effective_pct(w, now) for w in active.windows), default=None)
        return tooltip, t.usage_status(worst)

    def _update_tray(self, now: datetime | None = None) -> None:
        if not self.has_tray:
            return
        now = now or datetime.now(timezone.utc)
        tooltip, status = self._tray_status(now)
        pct, _label = self._gauge(now)
        number = f"{pct:.0f}" if pct is not None and self.settings.tray_number else None
        accounts = tuple(TrayAccount(a.number, a.name, a.active) for a in self._ordered_accounts())
        best = self._account_by_number(recommend(self._accounts(), now) or -1)
        self.tray.update(TrayState(tooltip=tooltip, status=status, accounts=accounts, pinned=self.pinned,
                                   auto=self.settings.auto_switch, best=best.name if best else None,
                                   number=number, bubble=self.settings.bubble))

    # ----- taskbar button -----
    def _update_taskbar(self, now: datetime) -> None:
        if self.taskbar is None or not self._window_visible():
            return
        pct, _label = self._gauge(now)
        show = self.settings.taskbar_progress and pct is not None
        self.taskbar.show(sysint.top_level_hwnd(self.root), pct if show else None,
                          t.usage_status(pct) if show else "none")

    def _taskbar_reset(self) -> None:
        if self.taskbar is not None:
            self.taskbar.reset()

    # ----- floating bubble -----
    def _open_bubble(self) -> None:
        self.bubble = Bubble(self.root, self.ui, on_click=self.show_window, on_moved=self._bubble_moved,
                             on_close=lambda: self._set_bubble(False),
                             position=(self.settings.bubble_x, self.settings.bubble_y))
        self._update_bubble(datetime.now(timezone.utc))

    def _set_bubble(self, enabled: bool) -> None:
        self.settings = self.settings.with_changes(bubble=enabled)
        self._save_settings()
        if self.bubble is not None and self.bubble.winfo_exists():
            self.bubble.destroy()
        self.bubble = None
        if enabled:
            self._open_bubble()
        self._update_tray()
        self._refresh_settings_dialog()
        self._reschedule_refresh()

    def _bubble_moved(self, x: int, y: int) -> None:
        self.settings = self.settings.with_changes(bubble_x=x, bubble_y=y)
        self._save_settings()

    def _update_bubble(self, now: datetime) -> None:
        if self.bubble is None:
            return
        active = self._active_account()
        pct, label = self._gauge(now)
        self.bubble.show(BubbleView(pct=None if pct is None else float(round(pct)), label=label,
                                    name=active.name if active else "", theme=t.theme_name()))

    # ----- account strip on the second monitor -----
    def _open_strip(self) -> None:
        self.strip = TaskbarStrip(self.root, self.ui, on_click=self.show_window, on_menu=self._strip_menu,
                                  on_moved=self._strip_moved, gap=self.settings.strip_gap,
                                  top=self.settings.strip == "top", wanted=not self._window_visible())
        self._update_strip(datetime.now(timezone.utc))

    def _on_window_shown_or_hidden(self, event: tk.Event) -> None:
        if event.widget is self.root:
            self._sync_strip()

    def _sync_strip(self) -> None:
        """The strip is on screen only while the window is not: in the tray or minimized."""
        if self.strip is not None and self.strip.winfo_exists():
            self.strip.set_wanted(not self._window_visible())

    def _set_strip(self, place: str) -> None:
        """"off", "taskbar" or "top". Another place starts from that place's own default spot."""
        gap = self.settings.strip_gap if place == self.settings.strip else None
        self.settings = self.settings.with_changes(strip=place, strip_gap=gap)
        self._save_settings()
        if self.strip is not None and self.strip.winfo_exists():
            self.strip.destroy()
        self.strip = None
        if place != "off":
            self._open_strip()
        self._refresh_settings_dialog()
        self._reschedule_refresh()

    def _strip_moved(self, gap: int) -> None:
        self.settings = self.settings.with_changes(strip_gap=gap)
        self._save_settings()

    def _strip_view(self, now: datetime) -> StripView:
        """The Claude account in use, followed by the Gemini one when Antigravity is signed in."""
        view = self._claude_strip_view(now)
        gemini = gemini_strip_view(self.antigravity, now, self.settings.ag_auto_limit)
        return view if gemini is None else replace(view, others=(gemini,))

    def _claude_strip_view(self, now: datetime) -> StripView:
        active = self._active_account()
        if active is None:
            return StripView(t.APP_NAME, None, (), "no account in use")
        pct, _label = self._gauge(now)
        plan = active.plan.label if active.plan is not None else ""
        look = {"where": CLAUDE_WHERE, "plan_kind": active.plan.kind if active.plan is not None else "",
                "email": active.email}
        if active.needs_relogin:
            return StripView(active.name, None, (), "sign in again", plan, **look)
        if active.status != "ok" or not active.windows:
            return StripView(active.name, None, (), "usage not readable", plan, **look)
        parts = tuple(Part(w.label, f"{effective_pct(w, now):.0f}%", t.usage_status(effective_pct(w, now)),
                           effective_pct(w, now))
                      for w in active.windows[:MAX_STRIP_PARTS])
        return StripView(active.name, None if pct is None else float(round(pct)), parts, "", plan, **look)

    def _update_strip(self, now: datetime) -> None:
        if self.strip is not None and self.strip.winfo_exists():
            self.strip.show(self._strip_view(now))

    def _strip_menu(self, x: int, y: int) -> None:
        best = self._account_by_number(recommend(self._accounts(), datetime.now(timezone.utc)) or -1)
        items = [MenuItem(icons.MONITOR, f"Open {t.APP_NAME}", self.show_window)]
        if best is not None:
            items.append(MenuItem(icons.SWITCH, f"Switch to best ({best.name})", self._switch_to_best, t.BRAND))
        items += [
            MenuItem(icons.CLOCK, "Refresh now", self.refresh),
            MenuItem(icons.PALETTE, "Settings…", self.open_settings),
            MenuItem(icons.MINUS_CIRCLE, "Hide this strip", lambda: self._set_strip("off")),
        ]
        PopupMenu(self.root, self.ui, items, x, y, own_focus=True)
