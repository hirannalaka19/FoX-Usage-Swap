"""Auto-switch for Gemini: move Antigravity to another account when the one in use fills up.

Pure logic, no Tk. The account Antigravity uses needs a switch when its 5-hour
limit reaches the chosen level, or its weekly limit is used up. It moves to the
best account next (ag.recommend: no Antigravity program uses it, most room left),
but only when that one is below the level and has weekly room itself. After a
switch it waits COOLDOWN before switching again, so quota that is slow to update
cannot make it hop back and forth. FoX can switch the Antigravity app only while
it is closed: when the app is open, it says once which account has room
("manual") so you can close Antigravity and switch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import antigravity_data as ag
from antigravity_data import AgAccount, AgState
from cswap_data import effective_pct

COOLDOWN = timedelta(minutes=10)
WEEK_FULL = 100.0


@dataclass(frozen=True)
class AgDecision:
    action: str                         # "none" | "switch" | "stuck" (needs a switch, nowhere to go)
                                        # | "manual" (the app is open: it must be closed to switch)
    target: AgAccount | None = None
    reason: str = ""                    # "design@example.com reached 96% of its 5-hour limit"
    key: str = ""                       # for "stuck": the same until the account's limit resets


def used(acct: AgAccount, kind: str, now: datetime) -> float | None:
    window = next((w for w in acct.windows if w.kind == kind), None)
    return effective_pct(window, now) if window is not None else None


def _full(acct: AgAccount, level: float, now: datetime) -> str:
    """Why the account cannot be used at `level` ("" when it can)."""
    five, week = used(acct, "five_hour", now), used(acct, "seven_day", now)
    if five is not None and five >= level:
        return f"{acct.email} reached {five:.0f}% of its 5-hour limit"
    if week is not None and week >= WEEK_FULL:
        return f"{acct.email} used up its weekly limit"
    return ""


def _reset_key(acct: AgAccount, kind: str = "stuck") -> str:
    resets = [w.resets_at.isoformat() for w in acct.windows if w.resets_at is not None]
    return f"{acct.email.lower()}|ag-auto-{kind}|{min(resets) if resets else ''}"


def decide(state: AgState | None, now: datetime, level: float, last_switch_at: datetime | None) -> AgDecision:
    if state is None:
        return AgDecision("none")
    acct = state.in_use()
    if acct is None or acct.blocked or not acct.windows:
        return AgDecision("none")
    reason = _full(acct, level, now)
    if not reason:
        return AgDecision("none")
    if last_switch_at is not None and now - last_switch_at < COOLDOWN:
        return AgDecision("none", reason=reason)
    best = ag.recommend(state, now)
    if best is None or best.email.lower() == acct.email.lower() or _full(best, level, now):
        return AgDecision("stuck", reason=reason, key=_reset_key(acct))
    host = state.current_host()
    if host is not None and (host.target not in ag.SWITCHABLE or (host.target == "app" and host.running)):
        return AgDecision("manual", best, reason, key=_reset_key(acct, "manual"))
    return AgDecision("switch", best, reason)
