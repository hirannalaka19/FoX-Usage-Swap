"""Gemini accounts in the main window (mixed into the app class).

Gemini accounts are the Google accounts Antigravity (App, IDE, CLI) signs in
with, managed by Antigravity Manager's `am`. They live in their own list next to
the Claude ones: auto-switch, alerts, the strip and every cswap action only ever
see Claude accounts. This mixin loads them (on its own thread), filters and draws
them, shows the Gemini account in use in the summary, signs in new ones
(`am login`) and switches through `am switch`.
"""

from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime

import ui_icons as icons

import antigravity_data as ag
import ui_theme as t
import view
from antigravity_data import AgAccount, AgState
from cswap_actions import SwitchResult
from error_log import log_exception
from app_actions import ICON_COPY, ICON_DELETE, ICON_MAIL, ICON_SWITCH
from app_list import ICON_ADD
from ui_ag_card import AgCardView, AntigravityCard, AntigravityRow, uses
from ui_card import CardActions
from ui_details import DetailActions
from ui_plan import draw_sparkle
from ui_shapes import put
from ui_widgets import MenuItem, PopupMenu, canvas_button, hover_bind, reset_canvas

# The filter names where the accounts are used: Claude Code in VS Code, Gemini in Antigravity.
PROVIDER_LABELS = {"all": "All", "claude": "VSCode", "gemini": "Antigravity"}
PROVIDER_TIPS = {"all": "Show Claude and Gemini accounts", "claude": "Show Claude accounts (VS Code)",
                 "gemini": "Show Gemini accounts (Antigravity)"}
FILTER_H = 32                    # the All / Claude / Antigravity switch above the search box
AG_SUMMARY_H = 58                # the Gemini row under the summary: now, best next, program
GEMINI = "GEMINI"


def _noop(*_args: object) -> None:
    return None


def already_on(state: AgState | None, acct: AgAccount, target: str) -> bool:
    """Every host a switch to `target` would change is already signed in with `acct`."""
    chosen = [h for h in (state.hosts if state else ()) if target in ("all", h.target)]
    key = acct.email.lower()
    return bool(chosen) and all(h.email is not None and h.email.lower() == key for h in chosen)


class AntigravityMixin:
    """Expects the app to provide: root, ui, s, fonts, shapes, settings, services, results, rows,
    inner, card_w, margin, query, toast, _focus_mode(), _render(), _save_settings(), _copy(), _background()."""

    antigravity: AgState | None = None
    ag_shown: list[AgAccount] = []
    ag_message: tk.Canvas | None = None
    ag_loading = False
    ag_switching = False

    # ----- loading -----
    def _start_antigravity_load(self) -> None:
        if self.services.load_antigravity is None or self.ag_loading:
            return
        self.ag_loading = True
        threading.Thread(target=self._load_antigravity, args=(self.services.load_antigravity,), daemon=True).start()

    def _load_antigravity(self, loader) -> None:
        """Worker thread: read Antigravity and report back through the result queue."""
        try:
            state = loader()
        except Exception as exc:            # Antigravity must never stop the Claude list from loading
            log_exception("antigravity load", exc)
            state = AgState((), (), datetime.now().astimezone(), f"Could not read Antigravity Manager: {exc}")
        self.results.put(("antigravity", state))

    def _on_antigravity(self, state: AgState | None) -> None:
        self.ag_loading = False
        changed = state != self.antigravity
        self.antigravity = state
        if changed and self.snapshot is not None:
            self._render()

    # ----- what is shown -----
    def _ag_available(self) -> bool:
        return self.antigravity is not None

    def _shows_claude(self) -> bool:
        return not self._ag_available() or self.settings.provider != "gemini"

    def _shows_ag(self) -> bool:
        return self._ag_available() and self.settings.provider != "claude"

    def _visible_ag(self, now: datetime) -> list[AgAccount]:
        state = self.antigravity
        if state is None or not self._shows_ag():
            return []
        in_use = state.in_use()
        if self.settings.view == "focus" and not self.query and in_use is not None:
            return [in_use]                 # like Claude: only the account in use, unless showing all
        found = [a for a in state.accounts if view.matches_text(self.query, a.name, a.email,
                                                                a.plan.label if a.plan else "", "gemini antigravity")]
        return view.sort_ag(found, self.settings.sort, now)

    def _ag_card_view(self, acct: AgAccount, now: datetime) -> AgCardView:
        state, target = self.antigravity, self.settings.ag_target
        return AgCardView(
            account=acct, minute=int(now.timestamp() // 60), width=self.card_w,
            hosts=state.hosts_of(acct) if state else (), target=target,
            command=f"am switch --target {target} {acct.email}",
            expanded=self.settings.is_expanded(acct.key) and not self.settings.compact,
            recommended=state is not None and ag.recommend(state, now) is acct,
        )

    def _ag_actions(self) -> CardActions:
        details = DetailActions(toggle_pause=_noop, edit_threshold=_noop, edit_priority=_noop, edit_note=_noop,
                                map_folder=_noop, unmap_folder=_noop)
        return CardActions(copy=self._copy, switch=self._ask_ag_switch, relogin=_noop, rename=_noop,
                           toggle_details=self._toggle_ag_details, menu=self._open_ag_menu, details=details,
                           drag_start=_noop, drag_move=_noop, drag_end=_noop)

    def _ag_kind(self) -> str:
        return AntigravityRow.kind if self.settings.compact else AntigravityCard.kind

    def _render_ag(self, now: datetime) -> None:
        maker = AntigravityRow if self.settings.compact else AntigravityCard
        actions = self._ag_actions()
        for acct in self.ag_shown:
            widget = self.rows.get(acct.key)
            if widget is None:
                widget = self.rows[acct.key] = maker(self.inner, self.ui, actions)
            widget.show(self._ag_card_view(acct, now), now)

    def _ag_cells(self) -> list[tk.Widget]:
        """A note about Antigravity (if any) and its cards, in list order."""
        cells: list[tk.Widget] = []
        note = self._ag_note()
        if note is not None:
            cells.append(self._draw_ag_message(*note))
        cells += [self.rows[a.key] for a in self.ag_shown if a.key in self.rows]
        return cells

    def _ag_in_use_cell(self) -> tk.Widget | None:
        """The card of the Gemini account in use, when it is in the list."""
        in_use = self.antigravity.in_use() if self.antigravity else None
        if in_use is None or in_use not in self.ag_shown:
            return None
        return self.rows.get(in_use.key)

    def _ag_note(self) -> tuple[str, str] | None:
        state = self.antigravity
        if state is None or not self._shows_ag():
            return None
        if state.error and not state.accounts:
            return "Antigravity Manager did not answer", state.error
        unmanaged = state.unmanaged_email()
        host = state.current_host()
        if unmanaged and host is not None:
            return (f"Antigravity {host.short} uses {unmanaged}",
                    "Antigravity Manager does not have this account, so its quota is unknown. "
                    "Press + and choose Gemini account to add it.")
        if not state.accounts and not self.query:
            return "No Gemini accounts yet", "Press + and choose Gemini account to sign one in."
        return None

    def _draw_ag_message(self, title: str, detail: str) -> tk.Canvas:
        if self.ag_message is None or not self.ag_message.winfo_exists():
            self.ag_message = tk.Canvas(self.inner, bg=t.BG, highlightthickness=0)
        c, s, f = self.ag_message, self.s, self.fonts
        h = int(96 * s)
        reset_canvas(c)
        c.configure(width=self.card_w, height=h)
        put(c, 0, 0, self.shapes.rounded(self.card_w, h, 16 * s, t.SURFACE, t.EDGE, s))
        draw_sparkle(c, self.ui, 18 * s, 16 * s, 12)
        c.create_text(38 * s, 16 * s, text=GEMINI, anchor="w", fill=t.GEMINI_BLUE, font=f.tiny)
        c.create_text(18 * s, 38 * s, text=t.ellipsize(f.strong, title, self.card_w - 36 * s), anchor="w",
                      fill=t.TEXT, font=f.strong)
        c.create_text(18 * s, 54 * s, text=detail, anchor="nw", fill=t.MUTED, font=f.small, width=self.card_w - 36 * s)
        return c

    # ----- summary line and filter -----
    def _ag_summary_key(self) -> tuple:
        state = self.antigravity
        if state is None:
            return ()
        host = state.current_host()
        acct = state.in_use()
        best = ag.recommend(state, datetime.now().astimezone())
        return (host.target if host else None, host.email if host else None, host.running if host else None,
                acct.name if acct else None, acct.plan.label if acct and acct.plan else None,
                best.email if best else None, state.error)

    def _draw_ag_summary(self, c: tk.Canvas, y: float, width: float) -> float:
        """Gemini's row under the summary, laid out like Claude's: now, best next, program.
        Returns the height used."""
        state = self.antigravity
        if state is None:
            return 0
        s, f = self.s, self.fonts
        h = (AG_SUMMARY_H - 8) * s
        put(c, self.margin, y, self.shapes.rounded(width, h, 12 * s, t.SURFACE_2))
        best = ag.recommend(state, datetime.now().astimezone())
        now_value, now_token, now_tip = self._ag_in_use_text(state)
        cols = [
            (f"{GEMINI} NOW", now_value, now_token, now_tip, "agnow", None),
            ("BEST NEXT", best.name if best else "—", "GREEN" if best else "MUTED",
             f"Click to switch Antigravity to {best.name}" if best else "No other Gemini account has more room",
             "agbest", (lambda: self._ask_ag_switch(best)) if best else None),
            ("PROGRAM", *self._ag_program_text(state), "agprog", None),
        ]
        col_w = width / len(cols)
        for i, (label, value, token, tip, tag, command) in enumerate(cols):
            x = self.margin + col_w * i + 14 * s
            if i == 0:
                draw_sparkle(c, self.ui, x, y + 16 * s, 11, tags=(tag,))
            else:
                c.create_text(x + 5 * s, y + 16 * s, text=icons.ARROW_UP if i == 1 else icons.MONITOR,
                              fill=t.FAINT, font=f.icon_small, tags=(tag,))
            c.create_text(x + 15 * s, y + 16 * s, text=label, anchor="w", fill=t.FAINT, font=f.tiny, tags=(tag,))
            c.create_text(x, y + 33 * s, text=t.ellipsize(f.strong, value, col_w - 22 * s), anchor="w",
                          fill=t.color(token), font=f.strong, tags=(tag,))
            hover_bind(c, tag, tip=tip, cursor="hand2" if command else "arrow")
            if command is not None:
                c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, run=command: run())
            if i:
                lx = self.margin + col_w * i
                c.create_line(lx, y + 12 * s, lx, y + h - 12 * s, fill=t.EDGE)
        return AG_SUMMARY_H * s

    @staticmethod
    def _ag_in_use_text(state: AgState) -> tuple[str, str, str]:
        host = state.current_host()
        if host is None or not host.email:
            return "Not signed in", "MUTED", "No Antigravity program is signed in"
        acct = state.in_use()
        where = f"Antigravity {host.short}" + (" (open)" if host.running else "")
        if acct is None:
            return host.email, "TEXT", f"{where} · {host.email} · not in Antigravity Manager"
        plan = f" · {acct.plan.label}" if acct.plan else ""
        return f"{acct.name}{plan}", "GEMINI_BLUE", f"{where} · {acct.email}"

    @staticmethod
    def _ag_program_text(state: AgState) -> tuple[str, str, str]:
        """Which Antigravity program the 'now' account belongs to: 'App · open'."""
        host = state.current_host()
        if host is None or not host.email:
            return "—", "MUTED", "No Antigravity program is signed in"
        signed_in = ", ".join(f"{h.label}: {h.email}" for h in state.hosts if h.email)
        return (f"{host.short} · open" if host.running else host.short), "TEXT", signed_in

    def _draw_provider_filter(self, c: tk.Canvas, y: float, right: float) -> float:
        """All / Claude / Gemini; returns the height used."""
        if not self._ag_available():
            return 0
        s, f = self.s, self.fonts
        h = (FILTER_H - 6) * s
        left = self.margin
        put(c, left, y, self.shapes.rounded(right - left, h, 9 * s, t.SURFACE_2))
        seg_w = (right - left - 6 * s) / len(PROVIDER_LABELS)
        for i, (key, label) in enumerate(PROVIDER_LABELS.items()):
            x1 = left + 3 * s + seg_w * i
            on = self.settings.provider == key
            canvas_button(c, self.ui, (x1, y + 3 * s, x1 + seg_w, y + h - 3 * s), tag=f"provider_{key}",
                          label=label, fg=t.TEXT if on else t.MUTED, bg=t.SURFACE if on else t.SURFACE_2,
                          hover=t.SURFACE if on else t.SURFACE_3, radius=7 * s, font=f.small,
                          tip=PROVIDER_TIPS[key],
                          command=lambda k=key: self._set_provider(k))
        return FILTER_H * s

    def _set_provider(self, provider: str) -> None:
        if provider != self.settings.provider:
            self.apply_setting("provider", provider)
            self.body.yview_moveto(0)

    # ----- actions -----
    def _toggle_ag_details(self, acct: AgAccount) -> None:
        self.settings = self.settings.toggle_expanded(acct.key)
        self._save_settings()
        self._render()

    def _ask_ag_switch(self, acct: AgAccount) -> None:
        state, target = self.antigravity, self.settings.ag_target
        where = ag.TARGET_LABELS.get(target, target)
        if already_on(state, acct, target):
            self.toast.show(f"Antigravity already uses {acct.name}", "info")
            return
        if acct.blocked:
            self.toast.show(f"{acct.name}: {acct.blocked}", "info")
            return
        if self.ag_switching:
            self.toast.show("A Gemini switch is already in progress", "info")
            return
        self.ag_switching = True
        self.toast.show(f"Switching {where} to {acct.name}…", "info")

        def work() -> SwitchResult:
            ag.switch(acct, target)
            return SwitchResult(True, f"{where} now uses {acct.name}")

        self._background("gemini switch", work, kind="ag_switched")

    def _open_ag_menu(self, acct: AgAccount, x: int, y: int) -> None:
        target = self.settings.ag_target
        items: list[MenuItem] = []
        if not already_on(self.antigravity, acct, target) and not acct.blocked:
            items.append(MenuItem(ICON_SWITCH, "Switch to this account", lambda: self._ask_ag_switch(acct), t.BRAND))
        items += [
            MenuItem(ICON_ADD, "Add a Gemini account…", self._ask_add_gemini),
            MenuItem(ICON_COPY, "Copy switch command", lambda: self._copy(f"am switch --target {target} {acct.email}")),
            MenuItem(ICON_MAIL, "Copy email", lambda: self._copy(acct.email)),
            MenuItem(ICON_DELETE, "Remove account…", lambda: self._ask_remove_gemini(acct), t.RED),
        ]
        PopupMenu(self.root, self.ui, items, x, y)

    def _ask_remove_gemini(self, acct: AgAccount) -> None:
        state = self.antigravity
        hosts = state.hosts_of(acct) if state else ()
        still = (f" {uses(hosts)} it now and stays signed in until you switch." if hosts else "")
        body = (f"Antigravity Manager forgets {acct.email} and its saved Google login.{still} "
                "You can add it again with + and Gemini account.")
        self._dialog(title=f"Remove {acct.name}?", body=body, confirm="Remove", danger=True,
                     on_confirm=lambda _v: self._remove_gemini(acct))

    def _remove_gemini(self, acct: AgAccount) -> None:
        def work() -> SwitchResult:
            ag.delete(acct)
            return SwitchResult(True, f"Removed {acct.name} from Antigravity Manager")
        self._background("gemini remove", work)

    def _ask_add_gemini(self) -> None:
        """Sign in a Google account with `am login`; Antigravity Manager saves it."""
        if self._login_busy():
            return
        body = ("A console window opens and your default browser shows the Google sign-in page. Sign in "
                "with the Google account you want to use for Gemini in Antigravity. Antigravity Manager "
                "saves it, and it shows up here. Nothing is switched.")
        self._dialog(title="Add a Gemini account", body=body, confirm="Sign in",
                     on_confirm=lambda _v: self._start_login(ag.start_login))
