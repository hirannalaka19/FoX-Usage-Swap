"""Remembered app settings (window place, pin, expanded cards, tray hints).

Stored as JSON in %APPDATA%\\FoXCSwapUsage\\settings.json. Every value is
validated on load, so a hand-edited or damaged file falls back to defaults.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

MIN_HEIGHT = 200
MAX_HEIGHT = 4000


@dataclass(frozen=True)
class AppSettings:
    x: int | None = None
    y: int | None = None
    height: int | None = None
    pinned: bool = False
    close_to_tray: bool = True
    tray_hint_shown: bool = False
    expanded: tuple[str, ...] = field(default_factory=tuple)  # account emails with details open
    order: tuple[str, ...] = field(default_factory=tuple)  # account emails, top first
    notified: tuple[str, ...] = field(default_factory=tuple)  # "email|kind|date" already announced

    def with_changes(self, **changes: object) -> AppSettings:
        return replace(self, **changes)

    def toggle_expanded(self, email: str) -> AppSettings:
        key = email.lower()
        current = set(self.expanded)
        current.symmetric_difference_update({key})
        return replace(self, expanded=tuple(sorted(current)))

    def is_expanded(self, email: str) -> bool:
        return email.lower() in self.expanded


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXCSwapUsage" / "settings.json"


def _int_or_none(value: object, low: int, high: int) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
        return value
    return None


def from_dict(raw: object) -> AppSettings:
    if not isinstance(raw, dict):
        return AppSettings()
    expanded = raw.get("expanded")
    emails = tuple(sorted({e.lower() for e in expanded if isinstance(e, str)})) if isinstance(expanded, list) else ()
    return AppSettings(
        x=_int_or_none(raw.get("x"), -100_000, 100_000),
        y=_int_or_none(raw.get("y"), -100_000, 100_000),
        height=_int_or_none(raw.get("height"), MIN_HEIGHT, MAX_HEIGHT),
        pinned=raw.get("pinned") is True,
        close_to_tray=raw.get("close_to_tray") is not False,
        tray_hint_shown=raw.get("tray_hint_shown") is True,
        expanded=emails,
        order=_email_list(raw.get("order"), keep_order=True),
        notified=tuple(n for n in raw.get("notified", []) if isinstance(n, str))[-50:]
        if isinstance(raw.get("notified"), list) else (),
    )


def load(path: Path | None = None) -> AppSettings:
    path = path or settings_path()
    try:
        return from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return AppSettings()


def save(settings: AppSettings, path: Path | None = None) -> bool:
    """Write atomically; returns False (never raises) if the disk write fails."""
    path = path or settings_path()
    data = asdict(settings)
    data["expanded"] = list(settings.expanded)
    data["order"] = list(settings.order)
    data["notified"] = list(settings.notified)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def _email_list(value: object, keep_order: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    seen: list[str] = []
    for item in value:
        if isinstance(item, str) and item.lower() not in seen:
            seen.append(item.lower())
    return tuple(seen if keep_order else sorted(seen))


def ordered_emails(current: list[str], order: tuple[str, ...]) -> list[str]:
    """Saved order first (only accounts that still exist), new accounts after."""
    present = [e.lower() for e in current]
    head = [e for e in order if e in present]
    return head + [e for e in present if e not in head]


def move(current: list[str], order: tuple[str, ...], email: str, where: str) -> tuple[str, ...]:
    """New order after moving one account: where is 'top', 'up' or 'down'."""
    emails = ordered_emails(current, order)
    key = email.lower()
    if key not in emails:
        return tuple(emails)
    i = emails.index(key)
    emails.pop(i)
    if where == "top":
        j = 0
    elif where == "up":
        j = max(0, i - 1)
    elif where == "down":
        j = min(len(emails), i + 1)
    else:
        j = i
    emails.insert(j, key)
    return tuple(emails)
