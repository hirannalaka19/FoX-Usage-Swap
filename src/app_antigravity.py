"""Gemini accounts in the main window (mixed into the app class).

Gemini accounts are the Google accounts Antigravity (the app and the CLI) signs in
with. They live in their own list next to the Claude ones: auto-switch, alerts,
the strip and every cswap action only ever see Claude accounts. This mixin loads
them (on its own thread), filters and draws them, shows the Claude and Gemini
accounts in use side by side in the summary, adds new ones (by a Google sign-in) and
switches between them by rewriting Antigravity's own login (see antigravity_login).
Antigravity can stay open when it follows a changed login (see antigravity_live);
an older one is closed first.
"""

from __future__ import annotations

import math
import threading
import tkinter as tk
import webbrowser
from datetime import datetime, timezone

import ag_auto
import antigravity_data as ag
import antigravity_live
import gemini_login
import gemini_store
import in_use
import toasts
import ui_theme as t
import view
from antigravity_data import AgAccount, AgState
from cswap_actions import SwitchResult
from cswap_data import Problem, recommend
from error_log import log_exception
from app_actions import ICON_DELETE, ICON_KEY, ICON_MAIL, ICON_SWITCH
from app_list import ICON_ADD
from ui_ag_card import LOCKED_PROBLEM, SIGN_IN_PROBLEM, AgCardView, AntigravityCard, AntigravityRow, uses
from ui_card import CardActions
from ui_details import DetailActions
from ui_now import CARD_H, draw_now_card
from ui_plan import draw_sparkle
from ui_shapes import put
from ui_widgets import MenuItem, PopupMenu, canvas_button, hover_bind, reset_canvas

# The filter names where the accounts are used: Claude Code in VS Code, Gemini in Antigravity.
PROVIDER_LABELS = {"all": "All", "claude": "VSCode", "gemini": "Antigravity"}
PROVIDER_TIPS = {"all": "Show Claude and Gemini accounts", "claude": "Show Claude accounts (VS Code)",
                 "gemini": "Show Gemini accounts (Antigravity)"}
FILTER_H = 32                    # the All / Claude / Antigravity switch above the search box
GEMINI = "GEMINI"
MAX_CARD_SCALE = 2.5             # the "In use now" card grows with the window up to this
CARD_SCALE_STEP = 0.05
TOOLBAR_ROOM = 120               # logical px kept for the filter and search when the list is open


def _noop(*_args: object) -> None:
    return None


def switch_target(state: AgState | None) -> str:
    """Where a switch goes: Antigravity's own login ("app"), or ~/.gemini when only a standalone
    Antigravity CLI is signed in ("cli")."""
    hosts = state.hosts if state else ()
    return "cli" if hosts and all(h.target == "cli" for h in hosts) else "app"


def already_on(state: AgState | None, acct: AgAccount) -> bool:
    """The program a switch changes is already signed in with `acct`."""
    target = switch_target(state)
    chosen = [h for h in (state.hosts if state else ()) if h.target == target]
    key = acct.email.lower()
    return bool(chosen) and all(h.email is not None and h.email.lower() == key for h in chosen)


def switched_note(target: str, acct: AgAccount, sign_in: bool = False) -> str:
    """`sign_in`: Antigravity may ask this account for one more sign-in (see antigravity_data.switch)."""
    if sign_in:
        return f"Switched. Antigravity may ask {acct.name} to sign in once"
    return f"Antigravity now uses {acct.name}" if target == "app" else f"Antigravity CLI now uses {acct.name}"


def card_problem(acct: AgAccount) -> Problem | None:
    """What a card says about the account's saved login, with a button to sign in again."""
    if acct.blocked:
        return None                    # the card says why it cannot be used at all
    if acct.locked:
        return LOCKED_PROBLEM          # also on the one in use: FoX cannot read its limits either
    # Said on the accounts a switch can go to: the one in use is signed in already.
    return SIGN_IN_PROBLEM if acct.needs_sign_in and not acct.active else None


def manual_note(decision: ag_auto.AgDecision, live: bool) -> str:
    """What the notification says when a switch is the user's click: why, where to, and what to expect."""
    target = decision.target
    after = "" if live else " FoX asks you to close Antigravity first."
    sign_in = f" {target.name} needs a new sign-in first." if target.needs_sign_in else ""
    return f"Antigravity: {decision.reason}.\n{target.email} has room. Switch now?{after}{sign_in}"


class AntigravityMixin:
    """Expects the app to provide: root, ui, s, fonts, shapes, settings, services, results, rows,
    inner, card_w, margin, query, toast, _focus_mode(), _render(), _save_settings(), _copy(), _background()."""

    antigravity: AgState | None = None
    ag_shown: list[AgAccount] = []
    ag_message: tk.Canvas | None = None
    ag_loading = False
    ag_switching = False
    ag_sign_in: threading.Event | None = None      # the Google sign-in waiting in the browser; set() drops it

    @property
    def ag_signing_in(self) -> bool:
        return self.ag_sign_in is not None
    last_ag_switch_at: datetime | None = None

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
            state = AgState((), (), datetime.now().astimezone(), f"Could not read Gemini accounts: {exc}")
        self.results.put(("antigravity", state))

    def _on_antigravity(self, state: AgState | None) -> None:
        self.ag_loading = False
        changed = state != self.antigravity
        self.antigravity = state
        if changed and self.snapshot is not None:
            self._render()
        self._run_ag_auto()

    def _run_ag_auto(self) -> None:
        """Gemini auto-switch: move Antigravity off its account when that one fills up (see ag_auto)."""
        if not self.settings.ag_auto_switch or self.ag_switching or self.antigravity is None:
            return
        now = datetime.now(timezone.utc)
        decision = ag_auto.decide(self.antigravity, now, float(self.settings.ag_auto_switch_pct),
                                  self.last_ag_switch_at, self.settings.ag_auto_limit)
        if decision.action == "switch":
            self.last_ag_switch_at = now
            target = decision.target
            self._ag_switch_now(target, success=f"Auto-switch: Antigravity now uses {target.email} "
                                                f"({decision.reason}).")
        elif decision.action == "manual":
            self._notify_once(decision.key, manual_note(decision, antigravity_live.follows_login()),
                              self._ag_switch_buttons(decision.target))
        elif decision.action == "stuck":
            self._notify_once(decision.key, f"Antigravity auto-switch: {decision.reason}, and no other "
                                            "Gemini account has room right now.")

    def _ag_switch_buttons(self, target: AgAccount) -> tuple[toasts.Button, ...]:
        """"Switch now" for a notification: the link names the account by a reference, never its email."""
        return (toasts.Button("Switch now", toasts.link("agswitch", toasts.reference(target.email),
                                                        key=self.link_key)),
                toasts.Button("Open", toasts.link("show")))

    def _handle_ag_link(self, ref: str, trusted: bool) -> None:
        """A link that asks to switch Antigravity: carried out for this app's own notification button,
        asked about in the window for any other (a web page can open such a link too)."""
        state = self.antigravity
        acct = next((a for a in state.accounts if toasts.reference(a.email) == ref), None) if state else None
        if acct is None:
            self.show_window()
            self.toast.show("Gemini accounts are still loading" if state is None
                            else "That Gemini account is not here any more", "info")
        elif trusted:
            self._ask_ag_switch(acct)
        else:
            self.show_window()
            self._dialog(title=f"Switch Antigravity to {acct.name}?",
                         body=("A link asked the app to switch the account Antigravity uses. Continue only "
                               "if you clicked a button on one of this app's own notifications."),
                         confirm="Switch", on_confirm=lambda _v: self._ask_ag_switch(acct))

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
        return view.sort_ag(found, self.settings.sort, now, self.settings.ag_auto_limit)

    def _ag_card_view(self, acct: AgAccount, now: datetime) -> AgCardView:
        state, watch = self.antigravity, self.settings.ag_auto_limit
        in_use_now = state is not None and state.in_use() is acct
        return AgCardView(
            account=acct, minute=int(now.timestamp() // 60), width=self.card_w,
            hosts=state.hosts_of(acct) if state else (),
            expanded=self.settings.is_expanded(acct.key) and not self.settings.compact,
            recommended=state is not None and ag.recommend(state, now, watch) is acct,
            auto_pct=float(self.settings.ag_auto_switch_pct) if self.settings.ag_auto_switch and in_use_now else None,
            watch=watch,
            problem=card_problem(acct),
        )

    def _ag_actions(self) -> CardActions:
        details = DetailActions(toggle_pause=_noop, edit_threshold=_noop, edit_priority=_noop, edit_note=_noop,
                                map_folder=_noop, unmap_folder=_noop)
        return CardActions(switch=self._ask_ag_switch, relogin=self._ask_sign_in_again,
                           rename=_noop, toggle_details=self._toggle_ag_details, menu=self._open_ag_menu,
                           details=details, drag_start=_noop, drag_move=_noop, drag_end=_noop)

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
            return "Could not read Gemini accounts", state.error
        unmanaged = state.unmanaged_email()
        host = state.current_host()
        if unmanaged and host is not None:
            return (f"Antigravity {host.short} uses {unmanaged}",
                    "This account is not in FoX's list yet, so its quota is unknown. "
                    "Press + and sign in with Google with it to see its quota.")
        if not state.accounts and not self.query:
            return "No Gemini accounts yet", "Press + and sign in with Google to add one."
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
    def _draw_in_use_card(self) -> None:
        """The summary when Gemini accounts are there too: the Claude and the Gemini account in use,
        side by side, each with its limits and a button to switch to the best one next."""
        now = datetime.now(timezone.utc)
        best = self._account_by_number(recommend(self._accounts(), now) or -1)
        auto_on, auto_pct = self.settings.auto_switch, f"{self._auto_level():g}"
        claude = in_use.claude_in_use(self._active_account(), best, now,
                                      f"auto at {auto_pct}%" if auto_on else "auto off")
        ag_on, ag_pct, watch = self.settings.ag_auto_switch, self.settings.ag_auto_switch_pct, self.settings.ag_auto_limit
        gemini = in_use.gemini_in_use(self.antigravity, now, f"auto at {ag_pct}%" if ag_on else "auto off", watch)
        ag_best = ag.recommend(self.antigravity, now, watch)
        if not self._changed("summary", (claude, gemini, best.number if best else None, self.list_folded,
                                         ag_best.email if ag_best else None, self.settings.main_email)):
            return
        c, s = self.summary, self.s
        reset_canvas(c)
        margin = self._card_margin()
        width = self._view_width() - 2 * margin
        ui = self._card_ui(self._card_scale())
        gap = 0 if self.list_folded else 8 * s              # the gadget is the card, edge to edge
        c.configure(height=int(draw_now_card(c, ui, margin, 0, width, (claude, gemini)) + gap))
        if best is not None:
            hover_bind(c, "best", tip=f"Click to switch Claude to {best.email} (Ctrl+B)")
            c.tag_bind("best", "<ButtonRelease-1>", lambda _e: self._ask_switch(best))
        if ag_best is not None:
            hover_bind(c, "agbest", tip=f"Click to switch Antigravity to {ag_best.email}")
            c.tag_bind("agbest", "<ButtonRelease-1>", lambda _e: self._ask_ag_switch(ag_best))
        main = self._main_account()
        main_note = f", main account {main.name}" if main else ""
        hover_bind(c, "auto", tip=f"Auto-switch on at {auto_pct}% of 5h{main_note}. Click to turn off" if auto_on
                   else f"Click to switch automatically at {auto_pct}% of the 5-hour limit")
        c.tag_bind("auto", "<ButtonRelease-1>", lambda _e: self.apply_setting("auto_switch", not auto_on))
        state = self.antigravity
        signed_in = ", ".join(f"{h.label}: {h.email}" + (" (open)" if h.running else "")
                              for h in state.hosts if h.email) if state else ""
        hover_bind(c, "agnow", tip=signed_in or "No Antigravity program is signed in", cursor="arrow")
        hover_bind(c, "agauto", tip=f"Gemini auto-switch on at {ag_pct}% of 5h. Click to turn off" if ag_on
                   else f"Click to switch Gemini automatically at {ag_pct}% of the 5-hour limit")
        c.tag_bind("agauto", "<ButtonRelease-1>", lambda _e: self.apply_setting("ag_auto_switch", not ag_on))

    def _card_scale(self) -> float:
        """How much bigger than normal the card is drawn: it grows with the window's width, as far as
        the screen's height allows, in steps of CARD_SCALE_STEP."""
        scale = min(self._view_width() / self.win_w, MAX_CARD_SCALE)
        room = self.wm.max_height() if getattr(self, "wm", None) is not None else None
        if room is not None:
            others = self.header.winfo_reqheight() + int((TOOLBAR_ROOM if not self.list_folded else 0) * self.s)
            scale = min(scale, (room - others) / ((CARD_H + 8) * self.s))
        steps = math.floor(scale / CARD_SCALE_STEP + 0.1)         # a pixel or two short of a step still counts
        return max(1.0, round(steps * CARD_SCALE_STEP, 2))

    def _card_ui(self, scale: float) -> t.Ui:
        """Fonts and pixel scale for the card at `scale` times its normal size (cached per size)."""
        if scale == 1.0:
            return self.ui
        ui = self.card_uis.get(scale)
        if ui is None:
            fonts = t.load_fonts(self.root, float(self.settings.zoom) * scale)
            ui = self.card_uis[scale] = t.Ui(self.shapes, fonts, self.s * scale)
        return ui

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

    def _ask_ag_switch(self, acct: AgAccount, anyway: bool = False) -> None:
        """`anyway`: the user chose to switch to an account that needs a new sign-in as it is."""
        if already_on(self.antigravity, acct):
            self.toast.show(f"Antigravity already uses {acct.name}", "info")
            return
        if acct.blocked:
            self.toast.show(f"{acct.name}: {acct.blocked}", "info")
            return
        if self.ag_switching:
            self.toast.show("A Gemini switch is already in progress", "info")
            return
        if acct.locked:
            self._ask_sign_in_again(acct)
            return
        if acct.needs_sign_in and not anyway:
            self._ask_sign_in_first(acct)
            return
        live = antigravity_live.follows_login()
        if switch_target(self.antigravity) == "app" and gemini_store.antigravity_running():
            if not live:
                self._ask_close_antigravity(acct)
                return
            self.root.focus_force()        # Antigravity looks at its login when it gets the focus back
        self.toast.show(f"Switching Antigravity to {acct.name}…", "info")
        self._ag_switch_now(acct, live=live)

    def _starts_over(self) -> str:
        """Said in a sign-in dialog while an earlier sign-in still waits in the browser."""
        return (" The Google sign-in that is still waiting in your browser is dropped."
                if self.ag_signing_in else "")

    def _ask_sign_in_first(self, acct: AgAccount) -> None:
        """Before a switch to an account whose saved logins lack the permission Antigravity now asks for."""
        body = (f"Antigravity now asks for a permission that FoX's saved login for {acct.email} does not have. "
                "Sign in to it once more here and it switches without a question from then on. If you switch "
                f"anyway, Antigravity may sign the account out and ask you to sign in there.{self._starts_over()}")
        self._dialog(title=f"{acct.name} needs a new sign-in", body=body, confirm="Sign in first",
                     on_confirm=lambda _v: self._sign_in_gemini(acct.email),
                     other=("Switch anyway", lambda: self._ask_ag_switch(acct, anyway=True)))

    def _ask_sign_in_again(self, acct: AgAccount) -> None:
        """Renew FoX's saved login for an account with the browser sign-in. Nothing is switched."""
        why = ("FoX's saved login for this account cannot be opened on this Windows account, so FoX cannot "
               "switch to it or read its limits. " if acct.locked else "")
        body = (f"{why}Your browser opens Google's sign-in page for {acct.email}. Allow access and FoX keeps the "
                f"new login for this account. Nothing is switched.{self._starts_over()}")
        self._dialog(title=f"Sign in to {acct.name} again", body=body, confirm="Sign in with Google",
                     on_confirm=lambda _v: self._sign_in_gemini(acct.email))

    def _ask_close_antigravity(self, acct: AgAccount, again: bool = False) -> None:
        """An Antigravity that does not follow a changed login: ask to close it, and again until it is."""
        if again:
            title = "Antigravity is still open"
            body = ("FoX can finish the switch once Antigravity is closed. Close every Antigravity window "
                    "(quit it in the tray too, if it is there), then press Switch now.")
        else:
            title = "Close Antigravity to switch"
            body = (f"To sign this version of Antigravity in with {acct.email}, FoX has to change its login "
                    "while it is closed. Close Antigravity (your chats are kept), then press Switch now. FoX "
                    "opens it again with the new account. Antigravity 2.43 and newer can stay open.")
        self._dialog(title=title, body=body, confirm="Switch now",
                     on_confirm=lambda _v: self._switch_once_closed(acct))

    def _switch_once_closed(self, acct: AgAccount) -> None:
        if gemini_store.antigravity_running():
            self._ask_close_antigravity(acct, again=True)
            return
        self.toast.show(f"Switching Antigravity to {acct.name}…", "info")
        self._ag_switch_now(acct, reopen=True)

    def _ask_if_followed(self, acct: AgAccount) -> None:
        """The login is changed, but Antigravity was not seen to take it: say what to look for."""
        body = (f"Antigravity's login is now {acct.email}, but FoX did not see Antigravity take it. Click "
                "Antigravity's window once: it reloads with the new account. If it stays on the old one, "
                "close Antigravity (your chats are kept) and press Open again.")
        self._dialog(title="Check Antigravity", body=body, confirm="Open again",
                     on_confirm=lambda _v: self._switch_once_closed(acct), other=("It worked", _noop))

    def _ag_switch_now(self, acct: AgAccount, success: str | None = None, reopen: bool = False,
                       live: bool = False) -> None:
        """Switch in the background; the result comes back as a toast (a notification when hidden).
        `reopen`: start Antigravity again afterwards (the user closed it for the switch).
        `live`: Antigravity may be open, it follows the new login (see antigravity_live)."""
        target = switch_target(self.antigravity)
        self.ag_switching = True

        def work() -> SwitchResult:
            is_open = target == "app" and gemini_store.antigravity_running()
            if is_open and not live:
                return SwitchResult(False, "Antigravity is open: close it, then press Switch again")
            sign_in = ag.switch(acct, target)
            note = switched_note(target, acct, sign_in) if success is None else (
                f"{success} Antigravity may ask it to sign in once." if sign_in else success)
            if not (is_open or reopen):
                return SwitchResult(True, note)
            since = antigravity_live.mark()
            try:
                ag.open_antigravity()            # an open one comes to the front and takes the new login
            except ag.AmError:
                return SwitchResult(True, f"{note}. Open Antigravity to use it")
            if is_open and not antigravity_live.followed(since):
                self.results.put(("ag_unsure", acct))
                return SwitchResult(True, f"Antigravity's login changed to {acct.name}")
            return SwitchResult(True, note)

        self._background("gemini switch", work, kind="ag_switched")

    def _open_ag_menu(self, acct: AgAccount, x: int, y: int) -> None:
        items: list[MenuItem] = []
        if not already_on(self.antigravity, acct) and not acct.blocked:
            items.append(MenuItem(ICON_SWITCH, "Switch to this account", lambda: self._ask_ag_switch(acct), t.BRAND))
        if acct.verify_url:
            link = acct.verify_url
            items.append(MenuItem(ICON_KEY, "Verify in browser", lambda: webbrowser.open(link), t.BRAND))
        items += [
            MenuItem(ICON_KEY, "Sign in again…", lambda: self._ask_sign_in_again(acct),
                     t.AMBER if acct.needs_sign_in else None),
            MenuItem(ICON_ADD, "Add a Gemini account…", self._ask_add_gemini),
            MenuItem(ICON_MAIL, "Copy email", lambda: self._copy(acct.email)),
            MenuItem(ICON_DELETE, "Remove account…", lambda: self._ask_remove_gemini(acct), t.RED),
        ]
        PopupMenu(self.root, self.ui, items, x, y)

    def _ask_remove_gemini(self, acct: AgAccount) -> None:
        state = self.antigravity
        hosts = state.hosts_of(acct) if state else ()
        still = (f" {uses(hosts)} it now and stays signed in until you switch." if hosts else "")
        body = (f"FoX forgets {acct.email} and its saved login.{still} Antigravity is not signed out. "
                "You can add it again with + and Sign in with Google.")
        self._dialog(title=f"Remove {acct.name}?", body=body, confirm="Remove", danger=True,
                     on_confirm=lambda _v: self._remove_gemini(acct))

    def _remove_gemini(self, acct: AgAccount) -> None:
        def work() -> SwitchResult:
            ag.delete(acct)
            return SwitchResult(True, f"Removed {acct.name}")
        self._background("gemini remove", work)

    def _ask_add_gemini(self) -> None:
        """Add a Gemini account by signing it in with the browser (see gemini_login)."""
        body = ("Your browser opens Google's sign-in page. Choose or sign in to the Google account you "
                "use for Gemini and allow access. FoX adds it here with its limits. Nothing is switched."
                f"{self._starts_over()}")
        self._dialog(title="Add a Gemini account", body=body, confirm="Sign in with Google",
                     on_confirm=lambda _v: self._sign_in_gemini(),
                     other=("Open Antigravity", lambda: self._start_login(
                         ag.start_login, done="Sign in inside Antigravity, then add the account here")))

    def _sign_in_gemini(self, again: str | None = None) -> None:
        """Browser sign-in in a worker thread; the result comes back as a toast and a refresh.
        `again`: the email of an account FoX has, whose login is being renewed.

        One sign-in waits at a time. Closing Google's page tells FoX nothing, so a sign-in that is
        still waiting is dropped when the next one starts, instead of blocking it until it times out."""
        if self.ag_sign_in is not None:
            self.ag_sign_in.set()
        dropped = self.ag_sign_in = threading.Event()
        known = self.antigravity.by_email(again) if again and self.antigravity else None
        name = known.name if known is not None else again
        self.toast.show("Finish the Google sign-in in your browser", "info")

        def work() -> SwitchResult:
            try:
                email = gemini_login.sign_in(hint=again, dropped=dropped)
            except gemini_login.SignInDropped:
                return SwitchResult(True, "")            # a newer sign-in took its place: nothing to say
            except gemini_login.GeminiLoginError as exc:
                return SwitchResult(False, str(exc))
            finally:
                if self.ag_sign_in is dropped:
                    self.ag_sign_in = None
            if again is None:
                return SwitchResult(True, f"Added {email}")
            if email.lower() != again.lower():           # another account was chosen on Google's page
                return SwitchResult(True, f"That was {email}. {name} still needs its own sign-in")
            return SwitchResult(True, f"Signed in to {email} again")
        self._background("gemini sign-in", work)
