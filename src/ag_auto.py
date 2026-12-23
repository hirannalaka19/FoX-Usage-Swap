"""Auto-switch for Gemini: move Antigravity to another account when the one in use fills up.

Pure logic, no Tk. The account Antigravity uses needs a switch when its 5-hour
limit reaches the chosen level, or its weekly limit is used up. An account has
two limits (one for the Gemini models, one for the Claude and GPT models): the
user chooses whether either counts (the fuller one) or only one of them (`watch`).

It moves to the account with the most room that no Antigravity program uses, is
below the level and has weekly room itself. One that would need a new sign-in in
Antigravity is taken only when no other account has real room. After a switch it
waits COOLDOWN before switching again, so quota that is slow to update cannot make
it hop back and forth. While the Antigravity app is open a switch reloads its
window, so it never happens by itself then: it says once which account has room
("manual"), and you press Switch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import antigravity_data as ag
from antigravity_data import WATCH_ANY, AgAccount, AgState
from cswap_data import Window, effective_pct

COOLDOWN = timedelta(minutes=10)
WEEK_FULL = 100.0


@dataclass(frozen=True)
class AgDecision:
    action: str                         # "none" | "switch" | "stuck" (needs a switch, nowhere to go)
                                        # | "manual" (the app is open: a switch is your click)
    target: AgAccount | None = None
    reason: str = ""                    # "design@example.com reached 96% of its 5-hour limit"
    key: str = ""                       # for "stuck": the same until the account's limit resets


def _window(acct: AgAccount, kind: str, watch: str) -> Window | None:
    return next((w for w in ag.watched_windows(acct, watch) if w.kind == kind), None)


def used(acct: AgAccount, kind: str, now: datetime, watch: str = WATCH_ANY) -> float | None:
    window = _window(acct, kind, watch)
    return effective_pct(window, now) if window is not None else None


def _limit_name(acct: AgAccount, kind: str, watch: str) -> str:
    """' (Gemini Models)' for an account with more than one limit: which of them the window is."""
    window = _window(acct, kind, watch)
    if window is None or len(acct.groups) < 2:
        return ""
    holders = [g for g in acct.groups if window in g.windows]
    owner = next((g for g in holders if g.kind == watch), holders[0] if holders else None)
    return f" ({owner.name})" if owner is not None else ""


def _full(acct: AgAccount, level: float, now: datetime, watch: str = WATCH_ANY) -> str:
    """Why the account cannot be used at `level` ("" when it can)."""
    five, week = used(acct, "five_hour", now, watch), used(acct, "seven_day", now, watch)
    if five is not None and five >= level:
        return f"{acct.email} reached {five:.0f}% of its 5-hour limit{_limit_name(acct, 'five_hour', watch)}"
    if week is not None and week >= WEEK_FULL:
        return f"{acct.email} used up its weekly limit{_limit_name(acct, 'seven_day', watch)}"
    return ""


def _reset_key(acct: AgAccount, watch: str, kind: str = "stuck") -> str:
    resets = [w.resets_at.isoformat() for w in ag.watched_windows(acct, watch) if w.resets_at is not None]
    return f"{acct.email.lower()}|ag-auto-{kind}|{min(resets) if resets else ''}"


def pick_target(state: AgState, now: datetime, level: float, watch: str = WATCH_ANY) -> AgAccount | None:
    """Where to go: an account no Antigravity program uses, usable and not full at the level."""
    pool: list[tuple[float, AgAccount]] = []
    for acct in state.accounts:
        room = ag.room_left(acct, now, watch)
        if (acct.active or acct.blocked or acct.locked or room is None or room <= 0.0
                or _full(acct, level, now, watch)):
            continue
        pool.append((room, acct))
    return ag.prefer_ready(pool)


def decide(state: AgState | None, now: datetime, level: float, last_switch_at: datetime | None,
           watch: str = WATCH_ANY) -> AgDecision:
    if state is None:
        return AgDecision("none")
    acct = state.in_use()
    if acct is None or acct.blocked or not acct.windows:
        return AgDecision("none")
    reason = _full(acct, level, now, watch)
    if not reason:
        return AgDecision("none")
    if last_switch_at is not None and now - last_switch_at < COOLDOWN:
        return AgDecision("none", reason=reason)
    best = pick_target(state, now, level, watch)
    if best is None:
        return AgDecision("stuck", reason=reason, key=_reset_key(acct, watch))
    host = state.current_host()
    if host is not None and (host.target not in ag.SWITCHABLE or (host.target == "app" and host.running)):
        return AgDecision("manual", best, reason, key=_reset_key(acct, watch, "manual"))
    return AgDecision("switch", best, reason)
