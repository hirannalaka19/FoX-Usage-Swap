"""System-facing behaviour of the app window (mixed into the app class).

Tray commands, global hotkeys, requests from a second copy or a notification
button, notifications (with quiet hours), alerts, the auto-switch rule,
start-with-Windows, the settings window, and showing / hiding / quitting.
"""

from __future__ import annotations

import sys
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path

import alerts
import app_settings as cfg
import auto_rule
import installer
import system_integration as sysint
import toasts
import ui_theme as t
from cswap_data import Account, Snapshot, recommend
from cswap_tools import AutoSwitcher
from error_log import log_exception
from resources import is_frozen, launch_command, resource_path
from tray import TrayIcon
from ui_settings import SettingsDialog, SettingsState
from ui_widgets import ConfirmDialog
from version import APP_VERSION

REBUILD_KEYS = ("theme", "zoom")
AUTO_KEYS = ("auto_switch_pct", "auto_weekly_pct", "auto_model", "return_main", "main_priority",
             "auto_leave_unknown")
AG_AUTO_KEYS = ("ag_auto_switch", "ag_auto_switch_pct", "ag_auto_limit")
SURFACE_KEYS = ("taskbar_progress", "tray_number")
MAX_ALERT_LINES = 3
SAVE_DELAY_MS = 800
QUIT_REQUEST = "quit"


class SystemMixin:
    """Expects the app to provide: root, services, settings, snapshot, toast, ui,
    tray_commands, refresh(), _render(), _rebuild_ui(), and the other mixins' helpers."""

    # ----- start / stop -----
    def _start_system(self) -> None:
        managed = self.services.system_features
        self.auto = AutoSwitcher(sysint.app_data_dir() / "auto.pid" if managed else None)
        self.hotkey = sysint.HotkeyListener(self.tray_commands)
        self.tray = TrayIcon(resource_path("logo.png"), self.tray_commands)
        self.has_tray = self.services.tray and self.tray.start()
        self.native_toasts = False
        self.link_key = toasts.new_key()             # notification buttons that switch carry it
        self.pending_request: str | None = None      # a link that arrived before the accounts were read
        instance = self.services.single_instance
        if instance is not None:
            instance.consume()            # ignore a stale note from an earlier run
        if not managed:
            return
        # Earlier versions ran `cswap auto` in the background; the app now applies its own rule.
        self.auto.stop_stale()
        # Notification buttons need the app id and the foxusageswap:// link type. The installed copy
        # owns that registration; any other copy only fills it in when it is missing.
        self.native_toasts = True
        if installer.should_register_shell(Path(sys.executable), is_frozen()):
            icon = installer.notification_icon(resource_path("logo.png"))
            self.native_toasts = installer.register_shell(launch_command(), icon)
        if self.settings.hotkey_enabled and not self.hotkey.start():
            self.root.after(1500, lambda: self.toast.show(f"{sysint.HOTKEY_TEXT} is taken by another app", "error"))

    def quit(self) -> None:
        self.closing = True
        self._save_settings(now=True)
        self.auto.stop()
        self.hotkey.stop()
        self.tray.stop()
        self.tooltips.hide()
        self._stop_surfaces()
        self._cancel_timers()
        if self.services.leave is not None:
            # The real app ends the process here instead of tearing Tk down: destroying every window,
            # font and image while worker threads are still around can make Tcl abort with a
            # "Fatal Error" box ("alloc: invalid block"). Everything is saved by now.
            self.root.withdraw()
            self.root.update_idletasks()
            self.services.leave()
            return
        self.root.destroy()

    def _cancel_timers(self) -> None:
        """Pending `after` jobs would fire into a window that no longer exists."""
        try:
            for job in self.root.tk.splitlist(self.root.tk.call("after", "info")):
                self.root.tk.call("after", "cancel", job)     # the callbacks themselves go with the widgets
        except tk.TclError:
            pass

    # ----- window visibility -----
    def _window_visible(self) -> bool:
        return self.root.state() not in ("withdrawn", "iconic")

    def show_window(self) -> None:
        was_hidden = not self._window_visible()
        self.wm.show()
        self._sync_strip()
        if was_hidden:
            self._taskbar_reset()
            self._reschedule_refresh()
        if was_hidden and self.snapshot is not None:
            age = (datetime.now(timezone.utc) - self.snapshot.taken_at).total_seconds()
            self._render()
            if age > 60:
                self.refresh()
        if was_hidden:
            self.root.after(600, self._offer_app_update)     # a new version was found while in the tray

    def _toggle_window(self) -> None:
        if self.root.state() == "withdrawn":
            self.show_window()
        else:
            self.root.withdraw()
            self._sync_strip()

    def _on_close(self) -> None:
        choice = self.settings.on_close if self.has_tray else "quit"
        if choice == "quit":
            self.quit()
        elif choice == "tray":
            self._hide_to_tray()
        else:
            self._ask_close()

    def _ask_close(self) -> None:
        """The close button: keep running in the tray, or quit."""
        where = ("the account in use shows in its strip: click it to bring this window back"
                 if self.settings.strip != "off" else "click the fox icon there to bring this window back")
        ConfirmDialog(self.root, self.ui, title=f"Close {t.APP_NAME}?",
                      body=f"Keep it running in the tray? Then {where}.\n\n"
                           "Settings > Windows can stop this question.",
                      confirm="Go to the tray", on_confirm=lambda _value: self._hide_to_tray(hint=False),
                      other=("Quit", self.quit))

    def _hide_to_tray(self, hint: bool = True) -> None:
        self.root.withdraw()
        self._sync_strip()
        if hint and not self.settings.tray_hint_shown:
            self.tray.notify("Still running in the tray. Right-click the fox icon to quit.")
            self.settings = self.settings.with_changes(tray_hint_shown=True)
            self._save_settings()

    def _poll_system(self) -> None:
        """Called from the main poll loop: a second copy or a notification button sent a request."""
        instance = self.services.single_instance
        request = instance.consume() if instance is not None else None
        if not request:
            return
        try:
            self.handle_request(request)
        except Exception as exc:  # a bad request from outside must never stop the app
            log_exception("request", exc)

    def handle_request(self, request: str) -> None:
        """"show", "quit", or a foxusageswap:// link such as foxusageswap://switch/3.

        Links can come from anywhere (a web page can open one), so a link that would switch the
        account is carried out directly only when it holds this run's key, which only the app's own
        notification buttons do. Any other one has to be confirmed in the window first.
        """
        if request == QUIT_REQUEST:
            self.quit()
            return
        command = toasts.parse_link(request)
        if command is None or command[0] == "show":
            self.show_window()
        elif command[0] not in toasts.GUARDED:
            self._handle_tray(command)
        elif command[0] == "agswitch":
            self._handle_ag_link(command[1], toasts.trusted(request, self.link_key))
        elif self.snapshot is None:
            self.pending_request = request           # carried out once the accounts are known
        elif toasts.trusted(request, self.link_key):
            self._handle_tray(command)
        else:
            self._confirm_link_switch(command)

    def _run_pending_request(self) -> None:
        request, self.pending_request = self.pending_request, None
        if request:
            self.root.after(0, lambda: self.handle_request(request))

    def _confirm_link_switch(self, command: tuple) -> None:
        """A switch asked for by a link without this run's key: show the window and ask."""
        if command[0] == "switch":
            target = self._account_by_number(int(command[1]))
        else:
            target = self._account_by_number(recommend(self._accounts(), datetime.now(timezone.utc)) or -1)
        self.show_window()
        active = self._active_account()
        if target is None:
            self.toast.show("That account is not here any more" if command[0] == "switch"
                            else "No account has more room right now", "info")
        elif active is not None and active.number == target.number:
            self.toast.show(f"Claude Code is already using {target.name}", "info")
        else:
            self._dialog(title=f"Switch to {target.name}?",
                         body=("A link asked the app to switch the account Claude Code uses. Continue only "
                               "if you clicked a button on one of this app's own notifications."),
                         confirm="Switch", on_confirm=lambda _v: self._ask_switch(target))

    # ----- settings -----
    def _save_settings(self, now: bool = False) -> None:
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        if now:
            cfg.save(self.settings, self.services.settings_path)
        else:
            self.save_job = self.root.after(SAVE_DELAY_MS, lambda: self._save_settings(now=True))

    def settings_state(self) -> SettingsState:
        autostart = sysint.autostart_enabled() if self.services.system_features else False
        accounts = tuple((a.email.lower(), a.name) for a in self._ordered_accounts())
        release = self.app_release
        return SettingsState(settings=self.settings, autostart=autostart, has_tray=self.has_tray,
                             accounts=accounts, models=auto_rule.model_names(self._accounts()),
                             app_version=APP_VERSION, app_latest=release.version if release else None,
                             app_checking=self.app_checking, app_busy=self.app_busy,
                             app_can_update=self.services.app_release is not None)

    def open_settings(self, position: tuple[int, int] | None = None, section: int = 0) -> None:
        if self.settings_dialog is not None and self.settings_dialog.winfo_exists():
            self.settings_dialog.lift()
            self.settings_dialog.focus_force()
            return
        self.show_window()
        self.settings_dialog = SettingsDialog(self.root, self.ui, self.settings_state, self.apply_setting,
                                              position, section)

    def _settings_actions(self) -> dict:
        return {
            "check_app": lambda: self._check_app(force=True),
            "update_app": self._ask_update_app,
            "backup_accounts": self._ask_backup,
            "restore_accounts": self._ask_restore,
            "export_history": self._export_history,
        }

    def _settings_setters(self) -> dict:
        return {
            "autostart": lambda v: self._set_autostart(bool(v)),
            "hotkey_enabled": lambda v: self._set_hotkey(bool(v)),
            "auto_switch": lambda v: self._set_auto_switch(bool(v)),
            "bubble": lambda v: self._set_bubble(bool(v)),
            "strip": lambda v: self._set_strip(str(v)),
            "main_email": lambda v: self._set_main(v if isinstance(v, str) else None),
        }

    def apply_setting(self, key: str, value: object) -> None:
        """Apply one settings change right away (or run a settings-window action)."""
        action = self._settings_actions().get(key)
        setter = self._settings_setters().get(key)
        if action is not None:
            action()
        elif setter is not None:
            setter(value)
        elif key in REBUILD_KEYS:
            self._set_look(key, value)
        else:
            self.settings = self.settings.with_changes(**{key: value})
            self._save_settings()
            self._render()
            if key in SURFACE_KEYS:
                self._update_surfaces()
            if key in AG_AUTO_KEYS:
                self._run_ag_auto()
            if key == "ag_auto_switch" and value:
                self._reschedule_refresh()           # fresh numbers every minute, from the tray too
            if key in AUTO_KEYS and self.snapshot is not None:
                self._run_auto_rule(self.snapshot)
            if key == "app_updates" and value:
                self._check_app()

    def _set_look(self, key: str, value: object) -> None:
        dialog = self.settings_dialog
        open_now = dialog is not None and dialog.winfo_exists()
        position = (dialog.winfo_x(), dialog.winfo_y()) if open_now else None
        section = dialog.section if open_now else 0
        if open_now:
            dialog.destroy()
        self.settings = self.settings.with_changes(**{key: value})
        self._save_settings()
        self._rebuild_ui()
        if position:
            self.settings_dialog = None
            self.open_settings(position, section)

    def _set_autostart(self, enabled: bool) -> None:
        if not self.services.system_features:
            return
        if sysint.set_autostart(enabled):
            self.toast.show("Will start with Windows" if enabled else "Will not start with Windows", "info")
        else:
            self.toast.show("Windows did not accept the startup change", "error")

    def _set_hotkey(self, enabled: bool) -> None:
        if enabled and self.services.system_features and not self.hotkey.start():
            self.toast.show(f"{sysint.HOTKEY_TEXT} is taken by another app", "error")
            enabled = False
        elif not enabled:
            self.hotkey.stop()
        self.settings = self.settings.with_changes(hotkey_enabled=enabled)
        self._save_settings()
        if enabled:
            missing = sysint.HOTKEY_BEST_TEXT not in self.hotkey.registered and self.services.system_features
            note = f" ({sysint.HOTKEY_BEST_TEXT} is taken by another app)" if missing else \
                f" · {sysint.HOTKEY_BEST_TEXT} switches to the best account"
            self.toast.show(f"{sysint.HOTKEY_TEXT} shows or hides the app{note}", "info")

    # ----- auto-switch -----
    def _set_auto_switch(self, enabled: bool) -> None:
        self.settings = self.settings.with_changes(auto_switch=enabled)
        self._save_settings()
        self._render()
        level = auto_rule.level_text(self._auto_level())
        main = self._main_account()
        extra = f" · main account {main.name}" if main else ""
        self.toast.show(f"Auto-switch on: moves at {level} of the 5-hour limit{extra}" if enabled
                        else "Auto-switch is off", "info")
        if enabled and self.snapshot is not None:
            self._run_auto_rule(self.snapshot)      # act now if the account is already past the level
        if enabled:
            self._reschedule_refresh()

    def _run_auto_rule(self, snap: Snapshot) -> None:
        """Switch away from the account in use when it fills up (see auto_rule)."""
        if not self.settings.auto_switch or self.switching or self._login_running():
            return
        now = datetime.now(timezone.utc)
        policy = self._auto_policy()
        decision = auto_rule.decide(snap, now, policy, self.last_switch_at)
        source = decision.source
        if decision.action == "switch":
            self._switch_now(decision.target, success=auto_rule.switch_message(decision, policy), announce=False)
        elif decision.action == "stuck":
            self._notify_once(f"{auto_rule.cycle_key(source)}|auto-stuck|{decision.reason}",
                              auto_rule.stuck_message(decision, policy))
        elif decision.action == "unknown" and source is not None:
            self._notify_once(f"{source.email.lower()}|auto-unknown|{now.date()}",
                              f"Auto-switch can't see {source.name}'s usage right now, so it can't act "
                              "until the next good reading.")

    def _auto_level(self, acct: Account | None = None) -> float:
        """The 5-hour level auto-switch uses for an account (the one in use unless given): its own
        "Switch away at" when it has one, else the app's."""
        acct = acct if acct is not None else self._active_account()
        policy = self._auto_policy()
        return auto_rule.level_for(acct, policy) if acct is not None else policy.level

    def _auto_policy(self) -> auto_rule.Policy:
        s = self.settings
        return auto_rule.Policy(level=float(s.auto_switch_pct), main_email=s.main_email,
                                model=s.auto_model or None, return_when=s.return_main,
                                priority=s.main_priority, weekly_level=float(s.auto_weekly_pct),
                                leave_unknown=s.auto_leave_unknown)

    def _set_main(self, email: str | None) -> None:
        self.settings = self.settings.with_changes(main_email=email.lower() if email else None)
        self._save_settings()
        self._render()
        main = self._main_account()
        self.toast.show(f"{main.name} is now the main account" if main else "No main account", "info")
        if self.snapshot is not None:
            self._run_auto_rule(self.snapshot)

    def _main_account(self):
        return auto_rule.find_main(self._accounts(), self.settings.main_email)

    def _login_running(self) -> bool:
        return self.login_proc is not None and self.login_proc.poll() is None

    # ----- tray, hotkeys and links -----
    def _tray_handlers(self) -> dict:
        return {
            "toggle": self._toggle_window,
            "show": self.show_window,
            "refresh": self.refresh,
            "best": self._switch_to_best,
            "auto": lambda: self._set_auto_switch(not self.settings.auto_switch),
            "bubble": lambda: self._set_bubble(not self.settings.bubble),
            "pin": self.toggle_pin,
            "add": self._ask_add_account,
            "settings": self.open_settings,
            "check_updates": lambda: self._check_app(force=True),
            "update": self._ask_update_app,
            "quit": self.quit,
        }

    def _handle_tray(self, command: tuple) -> None:
        name = command[0]
        if name == "switch":
            acct = self._account_by_number(int(command[1]))
            if acct is not None:
                self._ask_switch(acct)
            return
        handler = self._tray_handlers().get(name)
        if handler is not None:
            handler()

    def toggle_pin(self) -> None:
        self.pinned = not self.pinned
        self.root.attributes("-topmost", self.pinned)
        self.settings = self.settings.with_changes(pinned=self.pinned)
        self._save_settings()
        self._draw_header()
        self._update_tray()
        self.toast.show("Pinned on top" if self.pinned else "Unpinned", "info")

    # ----- notifications -----
    def _quiet_now(self) -> bool:
        return cfg.in_quiet_hours(self.settings.quiet_hours, datetime.now().hour)

    def _notify(self, message: str, buttons: tuple[toasts.Button, ...] = ()) -> bool:
        """A Windows notification (with buttons when possible). False during quiet hours."""
        if self._quiet_now():
            return False
        if self.native_toasts and toasts.show(t.APP_NAME, message, buttons):
            return True
        if self.has_tray:
            self.tray.notify(message)
        else:
            self.toast.show(message, "info")
        return True

    def _notify_once(self, key: str, message: str, buttons: tuple[toasts.Button, ...] = ()) -> None:
        fresh, remembered = alerts.pending([alerts.Alert(key, message)], self.settings.notified)
        if fresh and self._notify(message, buttons):     # held back in quiet hours: said later
            self.settings = self.settings.with_changes(notified=remembered)
            self._save_settings()

    def _report(self, message: str, ok: bool) -> None:
        """Result of an action: a toast, or a notification while the window is hidden. An action
        with nothing to say (an empty message) shows neither."""
        if not message:
            return
        if self._window_visible():
            self.toast.show(message, "ok" if ok else "error")
        elif not self._notify(message):
            self.toast.show(message, "ok" if ok else "error")     # quiet hours: seen when the window opens

    def _after_snapshot(self, previous: Snapshot | None, snap: Snapshot) -> None:
        """Announce what changed: account switched elsewhere, usage alerts, login expiry."""
        now = datetime.now(timezone.utc)
        self._run_pending_request()
        if previous is not None and not self.switching:
            before = next((a for a in previous.accounts if a.active), None)
            after = next((a for a in snap.accounts if a.active), None)
            if before and after and before.number != after.number:
                if after.number != self.expected_active:      # changed outside this app
                    self._notify(f"Now using {after.name}.")
                self.expected_active = None
        self._run_auto_rule(snap)
        self._announce_alerts(previous, snap, now)

    def _alert_buttons(self, usage_alert: bool) -> tuple[toasts.Button, ...]:
        buttons = [toasts.Button("Open", toasts.link("show"))]
        if usage_alert and not self.settings.auto_switch:
            buttons.insert(0, toasts.Button("Switch to best", toasts.link("best", key=self.link_key)))
        return tuple(buttons)

    def _announce_alerts(self, previous: Snapshot | None, snap: Snapshot, now: datetime) -> None:
        if not self.settings.alerts_enabled:
            return
        threshold = float(self.settings.alert_threshold)
        usage = alerts.usage_alerts(snap.accounts, now, threshold)
        due = alerts.login_alerts(snap.accounts, now) + usage
        due += alerts.reset_alerts(previous.accounts if previous else (), snap.accounts, now, threshold)
        fresh, remembered = alerts.pending(due, self.settings.notified)
        if not fresh:
            return
        lines = [alert.message for alert in fresh[:MAX_ALERT_LINES]]
        if len(fresh) > MAX_ALERT_LINES:
            lines.append(f"…and {len(fresh) - MAX_ALERT_LINES} more.")
        usage_keys = {alert.key for alert in usage}
        if not self._notify("\n".join(lines), self._alert_buttons(any(a.key in usage_keys for a in fresh))):
            return                                   # quiet hours: keep them for later
        self.settings = self.settings.with_changes(notified=remembered)
        self._save_settings()
