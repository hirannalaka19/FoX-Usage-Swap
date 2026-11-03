"""User actions for the FoX CSwap Usage window (mixed into the app class).

Copy, switch, re-login, add account, rename alias, reorder, details toggle,
and the per-card menu. Anything slow runs on a worker thread and reports back
through `self.results` so Tk is only touched from the main thread.
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable

import app_settings as cfg
import ui_theme as t
from cswap_actions import (
    normalize_alias, remove_account, set_alias, start_add_account, start_relogin, switch_account,
)
from cswap_data import Account, CswapError
from error_log import log_exception
from ui_widgets import ConfirmDialog, Field, MenuItem, PopupMenu

ICON_COPY = ""
ICON_MAIL = ""
ICON_SWITCH = ""
ICON_KEY = ""
ICON_RENAME = ""
ICON_TOP = ""
ICON_UP = ""
ICON_DOWN = ""
ICON_DELETE = ""


class ActionsMixin:
    """Expects the app to provide: root, shapes, fonts, s, toast, results,
    snapshot, settings, login_proc, switching, refresh(), _render(), _save_settings()."""

    # ----- helpers -----
    def _accounts(self) -> tuple[Account, ...]:
        return self.snapshot.accounts if self.snapshot else ()

    def _active_account(self) -> Account | None:
        return next((a for a in self._accounts() if a.active), None)

    def _active_number(self) -> int | None:
        active = self._active_account()
        return active.number if active else None

    def _account_by_number(self, number: int) -> Account | None:
        return next((a for a in self._accounts() if a.number == number), None)

    def _dialog(self, **kwargs) -> None:
        self.show_window()
        ConfirmDialog(self.root, self.shapes, self.fonts, self.s, **kwargs)

    # ----- copy / switch -----
    def _copy(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()
        self.toast.show(f"Copied  {text}")

    def _ask_switch(self, acct: Account) -> None:
        if self.switching:
            self.toast.show("A switch is already in progress", "info")
            return
        self.switching = True
        try:
            threading.Thread(target=self._switch_worker, args=(acct,), daemon=True).start()
        except RuntimeError as exc:
            self.switching = False
            self.toast.show(f"Could not start the switch: {exc}", "error")
            return
        self.toast.show(f"Switching to {acct.name}…", "info")

    def _switch_worker(self, acct: Account) -> None:
        """Always reports back, so 'switch in progress' can never get stuck."""
        try:
            result = switch_account(acct.number)
            ok = result.ok
            message = (f"Now using {acct.name} · open chats follow on their next message"
                       if ok else result.message)
        except Exception as exc:  # anything unexpected still ends the switch
            log_exception("switch worker", exc)
            ok, message = False, f"Switch failed: {exc}"
        self.results.put(("switched", (ok, message)))

    # ----- sign-in (re-login / add) -----
    def _login_busy(self) -> bool:
        if self.login_proc is not None and self.login_proc.poll() is None:
            self.toast.show("A sign-in window is already open", "info")
            return True
        return False

    def _start_login(self, starter: Callable[[], subprocess.Popen]) -> None:
        try:
            self.login_proc = starter()
        except CswapError as exc:
            self.toast.show(str(exc), "error")
            return
        self.toast.show("Finish the sign-in in the console window", "info")

    def _ask_relogin(self, acct: Account) -> None:
        if self._login_busy():
            return
        active = self._active_account()
        body = (f"A console window opens and your browser asks you to sign in as {acct.email}. "
                "The new login is then saved into cswap.")
        if not acct.active and active:
            body += f" Afterwards the app switches back to {active.name}."
        self._dialog(title=f"Re-login {acct.name}?", body=body, confirm="Start re-login",
                     on_confirm=lambda _v: self._start_login(
                         lambda: start_relogin(acct, self._active_number())))

    def _ask_add_account(self) -> None:
        if self._login_busy():
            return
        active = self._active_account()
        body = ("A console window opens and your browser asks you to sign in. "
                "Use the Claude account you want to add.")
        if active:
            body += f" Afterwards the app switches back to {active.name}."
        field = Field(label="Alias (optional)", hint="Short name, e.g. work or team-2",
                      validate=lambda v: self._alias_error(v, None))
        self._dialog(title="Add a Claude account", body=body, confirm="Sign in", field=field,
                     on_confirm=lambda v: self._start_login(
                         lambda: start_add_account(v or None, self._active_number())))

    # ----- alias -----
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
                     body=f"The alias is the short name cswap uses for {acct.email}.",
                     confirm="Save", field=field, on_confirm=lambda v: self._rename(acct, v))

    def _rename(self, acct: Account, value: str) -> None:
        if (value.strip().lower() or None) == acct.alias:
            return
        self.toast.show("Saving alias…", "info")
        threading.Thread(target=self._rename_worker, args=(acct.number, value), daemon=True).start()

    def _rename_worker(self, number: int, value: str) -> None:
        result = set_alias(number, value or None)
        self.results.put(("action", (result.ok, result.message)))

    # ----- remove -----
    def _ask_remove(self, acct: Account) -> None:
        body = (f"cswap forgets {acct.email}: its saved login, alias and settings are deleted. "
                "Your Claude account itself is not touched. To use it here again, add it with + and sign in.")
        if acct.active:
            body += (" This is the account Claude Code is using right now. Claude Code stays signed in to it, "
                     "but cswap will no longer switch back to it.")
        self._dialog(title=f"Remove {acct.name}?", body=body, confirm="Remove account", danger=True,
                     on_confirm=lambda _v: self._remove(acct))

    def _remove(self, acct: Account) -> None:
        self.toast.show(f"Removing {acct.name}…", "info")
        threading.Thread(target=self._remove_worker, args=(acct,), daemon=True).start()

    def _remove_worker(self, acct: Account) -> None:
        try:
            result = remove_account(acct.number)
            ok, message = result.ok, (f"Removed {acct.name}" if result.ok else result.message)
        except Exception as exc:  # always report back
            log_exception("remove worker", exc)
            ok, message = False, f"Remove failed: {exc}"
        self.results.put(("action", (ok, message)))

    # ----- order / details -----
    def _move(self, acct: Account, where: str) -> None:
        shown = [a.email.lower() for a in self._ordered_accounts()]  # what the user sees now
        new_order = cfg.move(shown, tuple(shown), acct.email, where)
        if new_order != tuple(shown):
            self.settings = self.settings.with_changes(order=new_order)
            self._save_settings()
            self._render()

    def _toggle_details(self, acct: Account) -> None:
        self.settings = self.settings.toggle_expanded(acct.email)
        self._save_settings()
        self._render()

    def _ordered_accounts(self) -> list[Account]:
        accounts = list(self._accounts())
        if not self.settings.order:
            return sorted(accounts, key=lambda a: (not a.active, a.number))
        rank = {e: i for i, e in enumerate(cfg.ordered_emails([a.email for a in accounts], self.settings.order))}
        return sorted(accounts, key=lambda a: rank.get(a.email.lower(), len(rank)))

    # ----- menu -----
    def _open_menu(self, acct: Account, x: int, y: int) -> None:
        ordered = self._ordered_accounts()
        index = next((i for i, a in enumerate(ordered) if a.number == acct.number), 0)
        items: list[MenuItem] = []
        if not acct.active:
            items.append(MenuItem(ICON_SWITCH, "Switch to this account", lambda: self._ask_switch(acct), t.BRAND))
        if index > 0:
            items.append(MenuItem(ICON_TOP, "Move to top", lambda: self._move(acct, "top")))
            items.append(MenuItem(ICON_UP, "Move up", lambda: self._move(acct, "up")))
        if index < len(ordered) - 1:
            items.append(MenuItem(ICON_DOWN, "Move down", lambda: self._move(acct, "down")))
        items += [
            MenuItem(ICON_RENAME, "Rename alias…", lambda: self._ask_rename(acct)),
            MenuItem(ICON_KEY, "Re-login…", lambda: self._ask_relogin(acct)),
            MenuItem(ICON_COPY, "Copy switch command", lambda: self._copy(acct.switch_command)),
            MenuItem(ICON_MAIL, "Copy email", lambda: self._copy(acct.email)),
            MenuItem(ICON_DELETE, "Remove account…", lambda: self._ask_remove(acct), t.RED),
        ]
        PopupMenu(self.root, self.shapes, self.fonts, self.s, items, x, y)
