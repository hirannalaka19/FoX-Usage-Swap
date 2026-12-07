"""Antigravity accounts in the main window (mixed into the app class).

Antigravity accounts live in their own list next to the Claude ones: auto-switch,
alerts, the strip and every cswap action only ever see Claude accounts. This
mixin loads them (on the refresh worker), filters and draws them, shows the
Antigravity account in use in the summary, and switches through `am`.
"""

from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime

import antigravity_data as ag
import ui_icons as icons
import ui_theme as t
import view
from antigravity_data import AgAccount, AgState
from cswap_actions import SwitchResult
from error_log import log_exception
from ui_ag_card import AgCardView, AntigravityCard, AntigravityRow
from ui_card import CardActions
from ui_details import DetailActions
from ui_shapes import put
from ui_widgets import canvas_button, hover_bind, reset_canvas

PROVIDER_LABELS = {"all": "All", "claude": "Claude", "antigravity": "Antigravity"}
FILTER_H = 32                    # the All / Claude / Antigravity switch above the search box
AG_SUMMARY_H = 42                # the "Antigravity in use" line under the summary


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
        return not self._ag_available() or self.settings.provider != "antigravity"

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
                                                                a.plan.label if a.plan else "", "antigravity")]
        return view.sort_ag(found, self.settings.sort, now)

    def _ag_card_view(self, acct: AgAccount, now: datetime) -> AgCardView:
        state, target = self.antigravity, self.settings.ag_target
        return AgCardView(
            account=acct, minute=int(now.timestamp() // 60), width=self.card_w,
            hosts=state.hosts_of(acct) if state else (), target=target,
            command=f"am switch --target {target} {acct.email}",
            expanded=self.settings.is_expanded(acct.key) and not self.settings.compact,
        )

    def _ag_actions(self) -> CardActions:
        details = DetailActions(toggle_pause=_noop, edit_threshold=_noop, edit_priority=_noop, edit_note=_noop,
                                map_folder=_noop, unmap_folder=_noop)
        return CardActions(copy=self._copy, switch=self._ask_ag_switch, relogin=_noop, rename=_noop,
                           toggle_details=self._toggle_ag_details, menu=_noop, details=details,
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
                    "Add it in Antigravity Manager to see it here.")
        if not state.accounts and not self.query:
            return "No Antigravity accounts yet", "Add one in Antigravity Manager; it shows up here."
        return None

    def _draw_ag_message(self, title: str, detail: str) -> tk.Canvas:
        if self.ag_message is None or not self.ag_message.winfo_exists():
            self.ag_message = tk.Canvas(self.inner, bg=t.BG, highlightthickness=0)
        c, s, f = self.ag_message, self.s, self.fonts
        h = int(96 * s)
        reset_canvas(c)
        c.configure(width=self.card_w, height=h)
        put(c, 0, 0, self.shapes.rounded(self.card_w, h, 16 * s, t.SURFACE, t.EDGE, s))
        c.create_text(18 * s, 16 * s, text=icons.CHIP, anchor="w", fill=t.VIOLET, font=f.icon_small)
        c.create_text(38 * s, 16 * s, text="ANTIGRAVITY", anchor="w", fill=t.VIOLET, font=f.tiny)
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
        return (host.target if host else None, host.email if host else None, acct.name if acct else None,
                acct.plan.label if acct and acct.plan else None, state.error)

    def _draw_ag_summary(self, c: tk.Canvas, y: float, width: float) -> float:
        """'ANTIGRAVITY NOW  name · Pro · App' under the summary; returns the height used."""
        state = self.antigravity
        if state is None:
            return 0
        s, f = self.s, self.fonts
        h = (AG_SUMMARY_H - 8) * s
        put(c, self.margin, y, self.shapes.rounded(width, h, 12 * s, t.SURFACE_2))
        x, cy = self.margin + 14 * s, y + h / 2
        c.create_text(x + 5 * s, cy, text=icons.CHIP, fill=t.VIOLET, font=f.icon_small)
        c.create_text(x + 15 * s, cy, text="ANTIGRAVITY NOW", anchor="w", fill=t.FAINT, font=f.tiny)
        vx = x + 15 * s + f.tiny.measure("ANTIGRAVITY NOW") + 12 * s
        value, token, tip = self._ag_in_use_text(state)
        c.create_text(vx, cy, text=t.ellipsize(f.strong, value, self.margin + width - 12 * s - vx), anchor="w",
                      fill=t.color(token), font=f.strong, tags=("agnow",))
        hover_bind(c, "agnow", tip=tip, cursor="arrow")
        return AG_SUMMARY_H * s

    @staticmethod
    def _ag_in_use_text(state: AgState) -> tuple[str, str, str]:
        host = state.current_host()
        if host is None or not host.email:
            return "Not signed in", "MUTED", "No Antigravity program is signed in"
        acct = state.in_use()
        where = f"Antigravity {host.short}" + (" (open)" if host.running else "")
        if acct is None:
            return f"{host.email} · {host.short}", "TEXT", f"{where} · not in Antigravity Manager"
        plan = f" · {acct.plan.label}" if acct.plan else ""
        return f"{acct.name}{plan} · {host.short}", "VIOLET", f"{where} · {acct.email}"

    def _draw_provider_filter(self, c: tk.Canvas, y: float, right: float) -> float:
        """All / Claude / Antigravity; returns the height used."""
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
                          tip=f"Show {label.lower()} accounts" if key != "all" else "Show Claude and Antigravity accounts",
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
            self.toast.show("An Antigravity switch is already in progress", "info")
            return
        self.ag_switching = True
        self.toast.show(f"Switching {where} to {acct.name}…", "info")

        def work() -> SwitchResult:
            ag.switch(acct, target)
            return SwitchResult(True, f"{where} now uses {acct.name}")

        self._background("antigravity switch", work, kind="ag_switched")
