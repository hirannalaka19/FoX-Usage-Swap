"""Other places the usage shows up (mixed into the app class).

The tray icon (with the usage number), the progress bar on the taskbar
button, the floating bubble and the dashboard window. All of them follow the
account Claude Code is using and are refreshed together after every render.
"""

from __future__ import annotations

from datetime import datetime, timezone

import auto_rule
import system_integration as sysint
import ui_theme as t
from cswap_data import Account, effective_pct, recommend
from tray import TrayAccount, TrayState
from ui_bubble import Bubble, BubbleView
from ui_dashboard import DashActions, Dashboard, DashModel

GAUGE_LABELS = {"five_hour": "5h", "seven_day": "7d"}
CHART_BUCKETS = {7: 28, 30: 30}      # points in the dashboard chart: four a day, or one a day


class SurfacesMixin:
    """Expects the app to provide: root, ui, services, settings, snapshot, history, tray, has_tray,
    status, pinned, and the other mixins' helpers."""

    def _start_surfaces(self) -> None:
        self.taskbar = sysint.TaskbarProgress() if self.services.system_features else None
        self.dashboard: Dashboard | None = None
        self.bubble: Bubble | None = None
        if self.settings.bubble:
            self._open_bubble()

    def _stop_surfaces(self) -> None:
        for window in (self.dashboard, self.bubble):
            if window is not None and window.winfo_exists():
                window.destroy()
        self.dashboard = self.bubble = None

    def _rebuild_surfaces(self) -> None:
        """Theme or size changed: recreate the bubble and the dashboard with the new look."""
        dash_open = self._dashboard_open()
        self._stop_surfaces()
        if self.settings.bubble:
            self._open_bubble()
        if dash_open:
            self.open_dashboard()

    def _surface_open(self) -> bool:
        """Something outside the main window is showing live numbers."""
        return self._dashboard_open() or self.bubble is not None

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
        self._update_dashboard(now)

    # ----- tray -----
    def _tray_status(self, now: datetime) -> tuple[str, str]:
        """(tooltip, status dot) for the account Claude Code is using."""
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

    # ----- dashboard -----
    def _dashboard_open(self) -> bool:
        return self.dashboard is not None and self.dashboard.winfo_exists()

    def open_dashboard(self) -> None:
        if self._dashboard_open():
            self.dashboard.deiconify()
            self.dashboard.lift()
            self.dashboard.focus_force()
            return
        actions = DashActions(
            show_list=self.show_window, open_settings=self.open_settings, refresh=self.refresh,
            toggle_auto=lambda: self.apply_setting("auto_switch", not self.settings.auto_switch),
            switch=self._ask_switch, set_range=lambda days: self.apply_setting("history_range", days),
            export_history=self._export_history, closed=self._dashboard_closed,
        )
        self.dashboard = Dashboard(self.root, self.ui, actions)
        self._update_dashboard(datetime.now(timezone.utc))
        self._reschedule_refresh()

    def _dashboard_closed(self) -> None:
        self.dashboard = None

    def _dash_series(self, active: Account | None, now: datetime) -> tuple:
        if active is None:
            return ()
        days = self.settings.history_range
        buckets = CHART_BUCKETS.get(days, 30)
        return tuple((w.kind, w.label, self.history.peaks(active.email, w.label, now, days, buckets))
                     for w in active.windows)

    def _dash_model(self, now: datetime) -> DashModel:
        active = self._active_account()
        on = self.settings.auto_switch
        return DashModel(
            active=active, accounts=tuple(self._ordered_accounts()),
            best=self._account_by_number(recommend(self._accounts(), now) or -1),
            minute=int(now.timestamp() // 60), status=self.status.split(" · ")[0], auto_on=on,
            auto_text=f"auto-switch on at {self.settings.auto_switch_pct}%" if on else "auto-switch off",
            series=self._dash_series(active, now), range_days=self.settings.history_range, theme=t.theme_name(),
        )

    def _update_dashboard(self, now: datetime) -> None:
        if self._dashboard_open():
            self.dashboard.show(self._dash_model(now), now.astimezone())
