"""The auto-switch rule. Pure decision logic; the app carries it out.

When the account Claude Code is using fills up, switch to another account with
room. "Fills up" means any of:

* its 5-hour usage reaches the chosen level (plans without a 5-hour limit,
  such as Ultra, are judged on their 7-day limit instead);
* its 7-day usage reaches the weekly level (off, or 95 / 98 / 100%);
* the weekly limit of the model you work with is used up;
* (option) its usage has been unreadable for a while, for example because
  Claude rate-limits the usage checks.

A main account can be set and used one of two ways:

* "first": stay on the main account; use the others only while it is full.
  Return to it when the other account fills up, or (option) as soon as the
  main account has room again.
* "last": save the main account; use the others first and fall back to the
  main account only when none of them has room. Leave the main account as
  soon as another account has room again.

An account only counts as "has room" when its usage reading is fresh, it is
signed in, not paused, below both levels, and the model you work with is not
used up on it. Accounts that report no separate limit for that model are
assumed to be able to run it.

Two things can be set per account, on its card: its own 5-hour level ("Switch
away at"), which then counts for that account instead of the app's, and a
priority: of the accounts with room, the one with the highest priority is used
first, and among equals the one with the most room.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from cswap_data import Account, Snapshot, Window, effective_pct, headroom

LEVELS = (85, 90, 95, 98)
DEFAULT_LEVEL = 95
WEEKLY_LEVELS = (0, 95, 98, 100)      # 0 = do not judge the 7-day limit
RETURN_WHEN = ("needed", "reset")     # "first" mode: back to main when the other fills up / as soon as main has room
PRIORITIES = ("first", "last")        # use the main account first, or save it for last
COOLDOWN = timedelta(minutes=3)       # after any switch, let fresh usage arrive before judging again
RETURN_MARGIN = 20.0                  # an early move needs this much room below the level (no ping-pong)
UNKNOWN_AFTER = timedelta(minutes=10)  # "leave when unreadable": how long the reading must be missing


@dataclass(frozen=True)
class Policy:
    level: float = DEFAULT_LEVEL
    main_email: str | None = None     # main account, lower-case
    model: str | None = None          # model limit name you work with, e.g. "Fable"; None = any
    return_when: str = "needed"
    priority: str = "first"           # "first" | "last"
    weekly_level: float = 100.0       # 0 = off
    leave_unknown: bool = False       # switch away when the account in use cannot be read


@dataclass(frozen=True)
class Decision:
    action: str                       # "none" | "switch" | "stuck" | "wait" | "unknown"
    source: Account | None = None     # account in use
    target: Account | None = None     # account to switch to (action "switch")
    pct: float = 0.0                  # usage that triggered the decision
    reason: str = ""                  # "limit" | "weekly" | "model" | "unknown" | "main_back" | "save_main"


def five_hour(account: Account) -> Window | None:
    return next((w for w in account.windows if w.kind == "five_hour"), None)


def seven_day(account: Account) -> Window | None:
    return next((w for w in account.windows if w.kind == "seven_day"), None)


def gate(account: Account) -> Window | None:
    """The window the level applies to: 5-hour, or 7-day for plans without one (Ultra)."""
    return five_hour(account) or seven_day(account)


def gate_name(account: Account) -> str:
    return "5-hour" if five_hour(account) is not None else "7-day"


def level_for(account: Account, policy: Policy) -> float:
    """The level that counts for one account: its own "Switch away at" when it has one, else the app's."""
    own = account.settings
    return float(own.threshold) if own is not None and own.threshold_overridden else policy.level


def priority_of(account: Account) -> int:
    """The account's own priority (0 unless set): a higher one is used first."""
    return account.settings.priority if account.settings is not None else 0


def level_text(level: float) -> str:
    """'95%' / '87.5%'."""
    return f"{level:g}%"


def model_window(account: Account, model: str | None) -> Window | None:
    """The account's own weekly limit for `model`, if it reports one."""
    if not model:
        return None
    key = model.lower()
    return next((w for w in account.windows if w.kind == "scoped" and key in w.label.lower()), None)


def model_used_up(account: Account, model: str | None, now: datetime) -> bool:
    window = model_window(account, model)
    return window is not None and effective_pct(window, now) >= 100


def model_names(accounts: tuple[Account, ...]) -> tuple[str, ...]:
    """Model limit names any account reports (choices for "the model you use")."""
    names: list[str] = []
    for acct in accounts:
        for window in acct.windows:
            if window.kind == "scoped" and window.label not in names:
                names.append(window.label)
    return tuple(sorted(names, key=str.lower))


def weekly_full(account: Account, now: datetime, policy: Policy) -> float | None:
    """7-day usage when it has reached the weekly level (None otherwise)."""
    window = seven_day(account)
    if window is None or five_hour(account) is None:
        return None                   # no 7-day window, or it is already the gate
    limit = policy.weekly_level if policy.weekly_level > 0 else 100.0
    pct = effective_pct(window, now)
    return pct if pct >= limit else None


def usable(account: Account, now: datetime, policy: Policy) -> bool:
    """A candidate to switch to: fresh usage, signed in, not paused, room below the levels."""
    if account.status != "ok" or account.stale or account.needs_relogin or not account.windows:
        return False
    if account.settings is not None and account.settings.disabled:
        return False                  # held out of rotation with cswap disable / Pause
    window = gate(account)
    if window is None or effective_pct(window, now) >= level_for(account, policy):
        return False
    if weekly_full(account, now, policy) is not None or model_used_up(account, policy.model, now):
        return False
    return True


def find_main(accounts: tuple[Account, ...], main_email: str | None) -> Account | None:
    if not main_email:
        return None
    return next((a for a in accounts if a.email.lower() == main_email.lower()), None)


def _best(candidates: list[Account], now: datetime) -> Account | None:
    """The highest priority first; among equals the most room, then the lowest number."""
    if not candidates:
        return None
    return max(candidates, key=lambda a: (priority_of(a), headroom(a, now) or 0.0, -a.number))


def _others(accounts: tuple[Account, ...], current: Account, main: Account | None, now: datetime,
            policy: Policy) -> list[Account]:
    """Usable accounts other than the current one and the main one."""
    return [a for a in accounts
            if a.number != current.number and (main is None or a.number != main.number) and usable(a, now, policy)]


def pick_target(accounts: tuple[Account, ...], current: Account, now: datetime, policy: Policy) -> Account | None:
    """Where to go when the current account fills up."""
    main = find_main(accounts, policy.main_email)
    main_ok = main is not None and main.number != current.number and usable(main, now, policy)
    if main_ok and policy.priority == "first":
        return main
    best_other = _best(_others(accounts, current, main, now, policy), now)
    if best_other is not None:
        return best_other
    return main if main_ok else None


def clear_room(account: Account, now: datetime, policy: Policy) -> bool:
    """Room well below the level, so moving there will not bounce straight back."""
    window = gate(account)
    return (window is not None and usable(account, now, policy)
            and effective_pct(window, now) < level_for(account, policy) - RETURN_MARGIN)


def early_move(accounts: tuple[Account, ...], current: Account, now: datetime,
               policy: Policy) -> tuple[Account, str] | None:
    """A move made before the current account fills up, depending on how the main account is used."""
    main = find_main(accounts, policy.main_email)
    if main is None:
        return None
    if policy.priority == "last" and current.number == main.number:
        # Save the main account: leave it as soon as another account has clear room again.
        ready = [a for a in _others(accounts, current, main, now, policy) if clear_room(a, now, policy)]
        target = _best(ready, now)
        return (target, "save_main") if target is not None else None
    if policy.priority == "first" and policy.return_when == "reset" and current.number != main.number:
        return (main, "main_back") if clear_room(main, now, policy) else None
    return None


def _unreadable_long_enough(current: Account, now: datetime) -> bool:
    return current.fetched_at is None or now - current.fetched_at >= UNKNOWN_AFTER


def _trigger(current: Account, now: datetime, policy: Policy) -> tuple[str, float] | None:
    """(reason, usage) when the account in use has filled up."""
    pct = effective_pct(gate(current), now)
    if model_used_up(current, policy.model, now):
        return "model", pct
    if pct >= level_for(current, policy):
        return "limit", pct
    weekly = weekly_full(current, now, policy) if policy.weekly_level > 0 else None
    return ("weekly", weekly) if weekly is not None else None


def decide(snapshot: Snapshot, now: datetime, policy: Policy, last_switch_at: datetime | None) -> Decision:
    current = next((a for a in snapshot.accounts if a.active), None)
    if current is None:
        return Decision("none")
    cooling = last_switch_at is not None and now - last_switch_at < COOLDOWN
    if current.status != "ok" or current.stale or gate(current) is None:
        if not (policy.leave_unknown and _unreadable_long_enough(current, now)):
            return Decision("unknown", current)
        return _move(snapshot, current, now, policy, cooling, "unknown", 0.0)
    pct = effective_pct(gate(current), now)
    early = early_move(snapshot.accounts, current, now, policy)
    if early is not None:
        target, reason = early
        return Decision("wait" if cooling else "switch", current, None if cooling else target, pct, reason)
    trigger = _trigger(current, now, policy)
    if trigger is None:
        return Decision("none", current, pct=pct)
    return _move(snapshot, current, now, policy, cooling, *trigger)


def _move(snapshot: Snapshot, current: Account, now: datetime, policy: Policy, cooling: bool,
          reason: str, pct: float) -> Decision:
    if cooling:
        return Decision("wait", current, pct=pct, reason=reason)
    target = pick_target(snapshot.accounts, current, now, policy)
    if target is None:
        return Decision("unknown" if reason == "unknown" else "stuck", current, pct=pct, reason=reason)
    return Decision("switch", current, target, pct, reason)


def cycle_key(account: Account) -> str:
    """Identifies the account's current limit window, so a notice is given once per window."""
    window = gate(account)
    stamp = window.resets_at.isoformat(timespec="minutes") if window and window.resets_at else "unknown"
    return f"{account.email.lower()}|{stamp}"


def switch_message(decision: Decision, policy: Policy) -> str:
    """Short plain-words notice for a switch the rule made (fits the notification bubble)."""
    source, target = decision.source, decision.target
    is_main = policy.main_email is not None and target.email.lower() == policy.main_email.lower()
    if decision.reason == "save_main":
        return f"Auto-switched to {target.name} to save main account {source.name}."
    head = f"Back on main account {target.name}" if is_main else f"Auto-switched to {target.name}"
    if decision.reason == "main_back":
        return f"{head}: its {gate_name(target)} limit reset."
    if decision.reason == "model":
        return f"{head}: {source.name}'s {policy.model} limit is used up."
    if decision.reason == "unknown":
        return f"{head}: {source.name}'s usage could not be read."
    limit = "7-day" if decision.reason == "weekly" else gate_name(source)
    return f"{head}: {source.name} hit {decision.pct:.0f}% of its {limit} limit."


def stuck_message(decision: Decision, policy: Policy) -> str:
    source = decision.source
    if decision.reason == "model":
        what = f"has used up its {policy.model} limit"
    else:
        limit = "7-day" if decision.reason == "weekly" else gate_name(source)
        what = f"is at {decision.pct:.0f}% of its {limit} limit"
    return f"{source.name} {what}, but no other account has room. Staying on {source.name}."
