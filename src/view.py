"""Which accounts to show and in what order: search, sort and drag-reorder logic."""

from __future__ import annotations

from datetime import datetime

from antigravity_data import AgAccount
from cswap_data import Account, effective_pct, headroom

SORT_LABELS = {"custom": "My order", "room": "Most room left", "name": "Name"}
SORTS = tuple(SORT_LABELS)


def matches(account: Account, query: str) -> bool:
    """Case-insensitive match on name, email, organization and plan; every word must match."""
    words = query.lower().split()
    if not words:
        return True
    haystack = " ".join(filter(None, (
        account.name, account.email, account.alias, account.organization,
        account.plan.label if account.plan else "",
    ))).lower()
    return all(word in haystack for word in words)


def matches_text(query: str, *fields: str) -> bool:
    """Every word of the query is in one of the fields (case-insensitive)."""
    haystack = " ".join(filter(None, fields)).lower()
    return all(word in haystack for word in query.lower().split())


def sort_ag(accounts: list[AgAccount], mode: str, now: datetime) -> list[AgAccount]:
    """Antigravity accounts: the one in use first, then by name, most room left, or as listed."""
    def room_left(a: AgAccount) -> float:
        return min((100.0 - effective_pct(w, now) for w in a.windows), default=-1.0)

    if mode == "name":
        return sorted(accounts, key=lambda a: (not a.active, a.name.lower()))
    if mode == "room":
        return sorted(accounts, key=lambda a: (not a.active, a.blocked is not None, -room_left(a)))
    return sorted(accounts, key=lambda a: not a.active)


def filter_accounts(accounts: tuple[Account, ...], query: str) -> list[Account]:
    return [a for a in accounts if matches(a, query)]


def custom_order(accounts: list[Account], order: tuple[str, ...]) -> list[Account]:
    """Saved order first; with no saved order the active account leads, then slot number."""
    if not order:
        return sorted(accounts, key=lambda a: (not a.active, a.number))
    rank = {email: i for i, email in enumerate(order)}
    return sorted(accounts, key=lambda a: (rank.get(a.email.lower(), len(rank)), a.number))


def sort_accounts(accounts: list[Account], mode: str, order: tuple[str, ...], now: datetime) -> list[Account]:
    if mode == "name":
        return sorted(accounts, key=lambda a: (a.name.lower(), a.number))
    if mode == "room":
        def room_key(a: Account) -> tuple[int, float, int]:
            room = headroom(a, now)
            return (0, -room, a.number) if room is not None else (1, 0.0, a.number)
        return sorted(accounts, key=room_key)
    return custom_order(accounts, order)


def move_before(emails: list[str], moved: str, before: str | None) -> tuple[str, ...]:
    """Order after dragging `moved` to sit just before `before` (None = to the end)."""
    moved, before = moved.lower(), before.lower() if before else None
    rest = [e.lower() for e in emails if e.lower() != moved]
    if moved not in (e.lower() for e in emails) or before == moved:
        return tuple(e.lower() for e in emails)
    index = rest.index(before) if before in rest else len(rest)
    return tuple(rest[:index] + [moved] + rest[index:])


def drop_index(centers: list[float], pointer: float) -> int:
    """Insertion index for a pointer position among item centers along one axis."""
    return sum(1 for c in centers if c < pointer)
