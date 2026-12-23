"""The Claude and Gemini accounts in use, as the main window's "In use now" card shows them.

Pure data: no Tk. Each side has the account's email, where it is used, its plan,
the 5-hour and weekly limits and any model limit such as Fable (used %, time to
reset) or a note saying why there
are no numbers, and the email of the best account to switch to next.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import antigravity_data as ag
from antigravity_data import AgState
from cswap_data import Account, Plan, Window, effective_pct, format_countdown

GAUGE_KINDS = (("five_hour", "5h"), ("seven_day", "7d"))
MAX_MODEL_GAUGES = 1             # the card has room for three rings a side


@dataclass(frozen=True)
class Gauge:
    label: str          # "5h" | "7d" | a model name such as "Fable"
    pct: float          # used, 0..100, whole numbers
    resets: str         # "1h 35m"; "" when not known
    model: bool = False  # a model's own limit (drawn in violet)


@dataclass(frozen=True)
class InUse:
    kind: str                       # "claude" | "gemini": whose logo and colours
    name: str                       # the account's email (or what is wrong, e.g. "Not signed in")
    where: str                      # status under the program: "auto at 95%", "open"
    plan: Plan | None
    gauges: tuple[Gauge, ...] = ()
    note: str = ""                  # instead of the gauges, e.g. "sign in again"
    best: str | None = None         # email of the account to switch to next


def gauges_of(windows: tuple[Window, ...], now: datetime) -> tuple[Gauge, ...]:
    """The 5-hour and weekly limits, in that order, then the model limits (e.g. Fable on Ultra)."""
    by_kind = {w.kind: w for w in windows}
    main = tuple(_gauge(by_kind[kind], label, now) for kind, label in GAUGE_KINDS if kind in by_kind)
    models = tuple(_gauge(w, w.label, now, model=True) for w in windows if w.kind == "scoped")
    return main + models[:MAX_MODEL_GAUGES]


def _gauge(window: Window, label: str, now: datetime, model: bool = False) -> Gauge:
    return Gauge(label, float(round(effective_pct(window, now))), format_countdown(window.resets_at, now), model)


def claude_in_use(active: Account | None, best: Account | None, now: datetime, where: str) -> InUse:
    best_name = best.email if best is not None else None
    if active is None:
        return InUse("claude", "No account in use", where, None, note="switch to an account", best=best_name)
    gauges = gauges_of(active.windows, now) if active.status == "ok" else ()
    note = "sign in again" if active.needs_relogin else "" if gauges else "usage not readable"
    return InUse("claude", active.email, where, active.plan, () if note else gauges, note, best_name)


def gemini_in_use(state: AgState | None, now: datetime, status: str = "",
                  watch: str = ag.WATCH_ANY) -> InUse | None:
    """None when Antigravity is not installed. `status` (e.g. "auto at 95%") replaces open / closed.
    `watch`: which of the account's limits the rings and the best account next go by."""
    if state is None:
        return None
    best = ag.recommend(state, now, watch)
    best_name = best.email if best is not None else None
    host = state.current_host()
    if host is None or not host.email:
        return InUse("gemini", "Not signed in", "", None, note="no Antigravity program is signed in",
                     best=best_name)
    where = status or ("open" if host.running else "closed")
    acct = state.in_use()
    if acct is None:
        return InUse("gemini", host.email, where, None, note="not in FoX's list yet", best=best_name)
    gauges = gauges_of(ag.watched_windows(acct, watch), now)
    note = "blocked" if acct.blocked else "" if gauges else "usage not readable"
    return InUse("gemini", acct.email, where, acct.plan, () if note else gauges, note, best_name)
