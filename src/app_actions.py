"""User actions for the FoX Usage Swap window (mixed into the app class).

Copy, switch, sign-in flows, alias, notes, cswap settings, folder mapping,
backup and restore, history export, terminal, reorder and the per-card menu. Anything slow runs on a worker thread and reports back
through `self.results`, so Tk is only touched from the main thread.
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog

import app_settings as cfg
import cswap_profile
import cswap_tools as tools
import ui_theme as t
import view
from cswap_actions import (
    SwitchResult, normalize_alias, remove_account, set_alias, start_add_account, start_relogin, switch_account,
)
from antigravity_data import AmError
from cswap_data import Account, CswapError, recommend
from cswap_version import MIN_VERSION, TOOL_NAME, UPGRADE_HINT
from error_log import log_exception
from ui_widgets import ConfirmDialog, Field, MenuItem, PopupMenu

ICON_COPY = ""
ICON_MAIL = ""
ICON_SWITCH = ""
ICON_KEY = ""
ICON_RENAME = ""
ICON_TOP = ""
ICON_DELETE = ""
ICON_NOTE = ""
ICON_TERMINAL = ""
ICON_STAR = ""
LOGIN_ATTENTION_DAYS = 7
BACKUP_NAME = "claude-accounts-backup.json"
HISTORY_NAME = "fox-usage-swap-history.csv"


def pick_folder(parent, title: str) -> str:
    return filedialog.askdirectory(parent=parent, title=title, mustexist=True) or ""


def pick_save_file(parent, title: str, name: str, kind: tuple[str, str]) -> str:
    return filedialog.asksaveasfilename(parent=parent, title=title, initialfile=name,
                                        defaultextension=kind[1].lstrip("*"), filetypes=[kind]) or ""


def pick_open_file(parent, title: str, kind: tuple[str, str]) -> str:
    return filedialog.askopenfilename(parent=parent, title=title, filetypes=[kind]) or ""


def chats_note(carry_on: bool) -> str:
    """What an open Claude Code chat does after a switch. Claude Code stops it once to ask which
    account to use, unless its own switch for that is off (cswap_profile.chats_carry_on)."""
    return "open chats follow on their next message" if carry_on else "an open chat asks once which account to use"


class ActionsMixin:
    """Expects the app to provide: root, ui, toast, results, snapshot, settings, login_proc,
    login_queue, switching, cswap_too_old(), refresh(), _render(), _save_settings(), show_window()."""

    # ----- helpers -----
    def _accounts(self) -> tuple[Account, ...]:
        return self.snapshot.accounts if self.snapshot else ()

    def _active_account(self) -> Account | None:
        """The account Claude Code is using."""
        return next((a for a in self._accounts() if a.active), None)

    def _active_number(self) -> int | None:
        active = self._active_account()
        return active.number if active else None

    def _account_by_number(self, number: int) -> Account | None:
        return next((a for a in self._accounts() if a.number == number), None)

    def _ordered_accounts(self) -> list[Account]:
        return view.custom_order(list(self._accounts()), self.settings.order)

    @staticmethod
    def _with_plan(acct: Account | None) -> str:
        if acct is None:
            return "—"
        return f"{acct.name} · {acct.plan.label}" if acct.plan else acct.name

    def _dialog(self, **kwargs) -> None:
        self.show_window()
        ConfirmDialog(self.root, self.ui, **kwargs)

    def _background(self, where: str, work: Callable[[], SwitchResult], kind: str = "action") -> None:
        """Run a cswap call off the UI thread; its result always comes back as a toast."""
        def run() -> None:
            try:
                result = work()
                ok, message = result.ok, result.message
            except Exception as exc:
                log_exception(where, exc)
                ok, message = False, f"{where.capitalize()} failed: {exc}"
            self.results.put((kind, (ok, message)))
        threading.Thread(target=run, daemon=True).start()

    # ----- copy / switch -----
    def _copy(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()
        self.toast.show(f"Copied  {text}")

    def _ask_switch(self, acct: Account) -> None:
        in_use = self._active_account()
        if self.switching:
            self.toast.show("A switch is already in progress", "info")
        elif in_use is not None and in_use.number == acct.number:
            self.toast.show(f"Claude Code is already using {acct.name}", "info")
        elif acct.needs_relogin:
            self._dialog(title=f"Re-login {acct.name} first",
                         body=(f"The saved login for {acct.name} has expired. Switching to it now would "
                               "sign Claude Code out. Sign in to it again instead?"),
                         confirm="Re-login", on_confirm=lambda _v: self._ask_relogin(acct))
        else:
            self._switch_now(acct)

    def _switch_now(self, acct: Account, success: str | None = None, announce: bool = True) -> None:
        self.switching = True
        self.last_switch_at = datetime.now(timezone.utc)
        self.expected_active = acct.number
        done = success or f"Now using {acct.name} · {chats_note(cswap_profile.chats_carry_on())}"

        def work() -> SwitchResult:
            result = switch_account(acct.number)
            return SwitchResult(True, done) if result.ok else result

        if announce:
            self.toast.show(f"Switching to {acct.name}…", "info")
        self._background("switch", work, kind="switched")

    def _switch_to_best(self) -> None:
        best = self._account_by_number(recommend(self._accounts(), datetime.now(timezone.utc)) or -1)
        if best is None:
            self.toast.show("No account has more room right now", "info")
        else:
            self._ask_switch(best)

    # ----- sign-in (re-login / add) -----
    def _login_busy(self) -> bool:
        if self.login_proc is not None and self.login_proc.poll() is None:
            self.toast.show("A sign-in window is already open", "info")
            return True
        return False

    def _start_login(self, starter: Callable[[], subprocess.Popen],
                     done: str = "Finish the sign-in in the console window") -> bool:
        try:
            self.login_proc = starter()
        except (CswapError, AmError) as exc:
            self.toast.show(str(exc), "error")
            return False
        self.toast.show(done, "info")
        return True

    LINK_STEPS = ("A console window opens with a sign-in link. Open it in a private browser window, "
                  "sign in, and paste the code back into the console.")
    BROWSER_STEPS = ("A console window opens and your default browser shows the Claude sign-in page. "
                     "Check that the browser is signed in to the right account before you approve.")
    STAYS = " The account Claude Code is using now stays signed in, and nothing is switched."

    def _sign_in_steps(self) -> str:
        return self.BROWSER_STEPS if self.settings.signin_browser else self.LINK_STEPS

    def _sign_in_supported(self) -> bool:
        if self.cswap_too_old():
            self.toast.show(f"Sign-in needs {TOOL_NAME} {MIN_VERSION} or newer. Update it with: {UPGRADE_HINT}",
                            "error")
            return False
        return True

    def _relogin_starter(self, acct: Account) -> Callable[[], subprocess.Popen]:
        browser = self.settings.signin_browser
        return lambda: start_relogin(acct, browser=browser)

    def _ask_relogin(self, acct: Account) -> None:
        if self._login_busy() or not self._sign_in_supported():
            return
        body = f"{self._sign_in_steps()} Sign in as {acct.email}; the new login is saved for {acct.name}.{self.STAYS}"
        self._dialog(title=f"Re-login {acct.name}?", body=body, confirm="Start re-login",
                     on_confirm=lambda _v: self._start_login(self._relogin_starter(acct)))

    def _ask_add_account(self) -> None:
        """Claude or Gemini? With Antigravity installed both can be added; the filter decides first."""
        if self._ag_available() and self.settings.provider == "gemini":
            self._ask_add_gemini()
        elif self._ag_available() and self.settings.provider == "all":
            self._dialog(title="Add an account", body="Which kind of account do you want to add?",
                         confirm="Claude account", on_confirm=lambda _v: self._ask_add_claude(),
                         other=("Gemini account", self._ask_add_gemini))
        else:
            self._ask_add_claude()

    def _ask_add_claude(self) -> None:
        if self._login_busy() or not self._sign_in_supported():
            return
        body = f"{self._sign_in_steps()} Use the Claude account you want to add.{self.STAYS}"
        field = Field(label="Alias (optional)", hint="Short name, e.g. work or team-2",
                      validate=lambda v: self._alias_error(v, None))
        self._dialog(title="Add a Claude account", body=body, confirm="Sign in", field=field,
                     on_confirm=lambda v: self._start_login(
                         lambda: start_add_account(v or None, browser=self.settings.signin_browser)))

    def _logins_needing_attention(self) -> list[Account]:
        """Accounts whose login is expired or ends within a week."""
        now = datetime.now(timezone.utc)
        horizon = LOGIN_ATTENTION_DAYS * 86400
        return [
            a for a in self._ordered_accounts()
            if a.needs_relogin or (a.login_expires_at is not None
                                   and (a.login_expires_at - now).total_seconds() < horizon)
        ]

    def _ask_relogin_all(self) -> None:
        if self._login_busy() or not self._sign_in_supported():
            return
        targets = self._logins_needing_attention()
        if not targets:
            self.toast.show("No login needs attention", "info")
            return
        names = ", ".join(a.name for a in targets)
        body = (f"You sign in to {len(targets)} accounts one after another: {names}. A console window "
                f"opens for each; make sure you sign in as the account it names.{self.STAYS}")
        self._dialog(title="Re-login all expiring accounts", body=body, confirm="Start",
                     on_confirm=lambda _v: self._begin_login_queue(targets))

    def _begin_login_queue(self, targets: list[Account]) -> None:
        self.login_queue = list(targets)
        self._start_next_login()

    def _start_next_login(self) -> None:
        acct = self.login_queue.pop(0)
        if self._start_login(self._relogin_starter(acct)):
            left = len(self.login_queue)
            self.toast.show(f"Sign in as {acct.name}" + (f" · {left} more after this" if left else ""), "info")
        else:
            self.login_queue = []

    def _poll_login(self) -> None:
        """Called from the main poll loop: move on when a sign-in console closes."""
        proc = self.login_proc
        if proc is None or proc.poll() is None:
            return
        code, self.login_proc = proc.returncode, None
        if self.login_queue and code == 0:
            self._start_next_login()
            return
        self.login_queue = []
        self.toast.show("Sign-in finished" if code == 0 else "Sign-in window closed", "ok" if code == 0 else "info")
        self.refresh()

    # ----- alias / note -----
    def _alias_error(self, value: str, acct: Account | None) -> str | None:
        """Empty is allowed (no alias / remove alias)."""
        if not value.strip():
            return None
        try:
            alias = normalize_alias(value)
        except ValueError as exc:
            return str(exc)
        for other in self._accounts():
            if other.alias == alias and (acct is None or other.number != acct.number):
                return f"Already used by #{other.number}."
        return None

    def _ask_rename(self, acct: Account) -> None:
        field = Field(label="Alias", initial=acct.alias or "", hint="Leave empty to remove the alias",
                      validate=lambda v: self._alias_error(v, acct))
        self._dialog(title=f"Rename {acct.name}",
                     body=f"The alias is the short name shown for {acct.email}.",
                     confirm="Save", field=field, on_confirm=lambda v: self._rename(acct, v))

    def _rename(self, acct: Account, value: str) -> None:
        if (value.strip().lower() or None) != acct.alias:
            self._background("rename", lambda: set_alias(acct.number, value or None))

    def _ask_note(self, acct: Account) -> None:
        def too_long(value: str) -> str | None:
            return f"Keep it under {cfg.MAX_NOTE_LEN} characters." if len(value) > cfg.MAX_NOTE_LEN else None

        field = Field(label="Note", initial=self.settings.note_for(acct.email),
                      hint="Shown on the card. Leave empty to remove it.", validate=too_long)
        self._dialog(title=f"Note for {acct.name}",
                     body="For example who owns this account, or when it renews. Only stored in this app.",
                     confirm="Save", field=field, on_confirm=lambda v: self._save_note(acct, v))

    def _save_note(self, acct: Account, text: str) -> None:
        self.settings = self.settings.with_note(acct.email, text)
        self._save_settings()
        self._render()

    # ----- remove -----
    def _ask_remove(self, acct: Account) -> None:
        body = (f"{acct.email} is forgotten here: its saved login, alias and settings are deleted. "
                "Your Claude account itself is not touched. To use it here again, add it with + and sign in.")
        if acct.active:
            body += (" This is the account Claude Code is using right now. Claude Code stays signed in to it, "
                     "but the app can no longer switch back to it.")
        self._dialog(title=f"Remove {acct.name}?", body=body, confirm="Remove account", danger=True,
                     on_confirm=lambda _v: self._remove(acct))

    def _remove(self, acct: Account) -> None:
        def work() -> SwitchResult:
            result = remove_account(acct.number)
            return SwitchResult(True, f"Removed {acct.name}") if result.ok else result

        self.toast.show(f"Removing {acct.name}…", "info")
        self._background("remove", work)

    # ----- cswap settings -----
    def _toggle_pause(self, acct: Account) -> None:
        paused = not (acct.settings.disabled if acct.settings else False)
        self._background("pause", lambda: tools.set_paused(acct.number, paused))

    def _ask_threshold(self, acct: Account) -> None:
        current = acct.settings

        def problem(value: str) -> str | None:
            if not value.strip():
                return None
            try:
                tools.parse_threshold(value)
            except ValueError as exc:
                return str(exc)
            return None

        initial = f"{current.threshold:g}" if current and current.threshold_overridden else ""
        field = Field(label="Switch away at (% used)", initial=initial,
                      hint=f"{tools.THRESHOLD_MIN:g} to {tools.THRESHOLD_MAX:g}. Leave empty to use the "
                           f"app's level ({self.settings.auto_switch_pct}%).",
                      validate=problem)
        self._dialog(title=f"Switch-away point for {acct.name}",
                     body=("Auto-switch leaves this account, and stops choosing it, once its 5-hour usage "
                           "reaches this level. Other accounts keep the level set in Settings."),
                     confirm="Save", field=field,
                     on_confirm=lambda v: self._background("threshold", lambda: tools.set_threshold(
                         acct.number, tools.parse_threshold(v) if v.strip() else None)))

    def _ask_priority(self, acct: Account) -> None:
        def problem(value: str) -> str | None:
            try:
                tools.parse_priority(value)
            except ValueError as exc:
                return str(exc)
            return None

        initial = str(acct.settings.priority) if acct.settings else "0"
        field = Field(label="Priority", initial=initial,
                      hint=f"{tools.PRIORITY_MIN} to {tools.PRIORITY_MAX}. Higher numbers are used first.",
                      validate=problem)
        self._dialog(title=f"Priority for {acct.name}",
                     body=("When auto-switch picks the next account, the one with the highest priority that "
                           "has room is used first. Accounts with the same priority go by the most room left."),
                     confirm="Save", field=field,
                     on_confirm=lambda v: self._background("priority", lambda: tools.set_priority(
                         acct.number, tools.parse_priority(v))))

    # ----- folders (cswap map) -----
    def _ask_map_folder(self, acct: Account) -> None:
        folder = pick_folder(self.root, f"Folder that should always use {acct.name}")
        if folder:
            self._background("map", lambda: tools.map_folder(acct.number, str(Path(folder))))

    def _unmap_folder(self, _acct: Account, folder: str) -> None:
        self._background("unmap", lambda: tools.unmap_folder(folder))

    # ----- backup / restore / history export -----
    def _ask_backup(self) -> None:
        body = ("Every account's login is written into one file. Anyone who gets that file can use your "
                "Claude accounts, so keep it somewhere private and never share or upload it.")
        self._dialog(title="Back up all accounts?", body=body, confirm="Choose where to save",
                     on_confirm=lambda _v: self._backup())

    def _backup(self) -> None:
        path = pick_save_file(self.root, "Save the account backup", BACKUP_NAME, ("Backup file", "*.json"))
        if path:
            self._background("backup", lambda: tools.export_accounts(path))

    def _ask_restore(self) -> None:
        path = pick_open_file(self.root, "Choose an account backup", ("Backup file", "*.json"))
        if not path:
            return
        body = (f"The accounts from {Path(path).name} are added. Accounts you already have stay as they are. "
                "Only restore a backup you made yourself.")
        self._dialog(title="Restore accounts from this backup?", body=body, confirm="Restore",
                     on_confirm=lambda _v: self._background("restore", lambda: tools.import_accounts(path)))

    def _export_history(self) -> None:
        path = pick_save_file(self.root, "Save the usage history", HISTORY_NAME, ("Spreadsheet (CSV)", "*.csv"))
        if not path:
            return
        try:
            rows = self.history.export_csv(Path(path))
        except OSError as exc:
            self.toast.show(f"Could not save the file: {exc}", "error")
            return
        self.toast.show(f"Saved {rows} readings to {Path(path).name}")

    # ----- terminal -----
    def _open_terminal(self, acct: Account) -> None:
        if acct.needs_relogin:
            self.toast.show(f"Re-login {acct.name} first", "error")
            return
        try:
            tools.open_terminal_as(acct)
        except CswapError as exc:
            self.toast.show(str(exc), "error")
            return
        self.toast.show(f"Opened a terminal running as {acct.name}", "info")

    # ----- order / details -----
    def _move_to_top(self, acct: Account) -> None:
        emails = [a.email for a in self._ordered_accounts()]
        order = view.move_before(emails, acct.email, emails[0] if emails else None)
        self.settings = self.settings.with_changes(order=order, sort="custom")
        self._save_settings()
        self._render()

    def _toggle_details(self, acct: Account) -> None:
        self.settings = self.settings.toggle_expanded(acct.email)
        self._save_settings()
        self._render()

    # ----- menu -----
    def _open_menu(self, acct: Account, x: int, y: int) -> None:
        items: list[MenuItem] = []
        if not acct.active:
            items.append(MenuItem(ICON_SWITCH, "Switch to this account", lambda: self._ask_switch(acct), t.BRAND))
        items.append(MenuItem(ICON_TERMINAL, "Open a terminal as this account", lambda: self._open_terminal(acct)))
        is_main = self.settings.main_email == acct.email.lower()
        items.append(MenuItem(ICON_STAR, "Stop using as main account" if is_main else "Make main account",
                              lambda: self._set_main(None if is_main else acct.email)))
        ordered = self._ordered_accounts()
        if not ordered or ordered[0].number != acct.number or self.settings.sort != "custom":
            items.append(MenuItem(ICON_TOP, "Move to top", lambda: self._move_to_top(acct)))
        items += [
            MenuItem(ICON_RENAME, "Rename alias…", lambda: self._ask_rename(acct)),
            MenuItem(ICON_NOTE, "Edit note…", lambda: self._ask_note(acct)),
            MenuItem(ICON_KEY, "Re-login…", lambda: self._ask_relogin(acct)),
            MenuItem(ICON_COPY, "Copy switch command", lambda: self._copy(acct.switch_command)),
            MenuItem(ICON_MAIL, "Copy email", lambda: self._copy(acct.email)),
            MenuItem(ICON_DELETE, "Remove account…", lambda: self._ask_remove(acct), t.RED),
        ]
        PopupMenu(self.root, self.ui, items, x, y)
