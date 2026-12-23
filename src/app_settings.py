"""Remembered app settings: window place, look, list options, notes, alerts.

Stored as JSON in the FoXUsageSwap folder under APPDATA. Every value is
validated on load, so a hand-edited or damaged file falls back to defaults.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

MIN_HEIGHT = 200
MAX_HEIGHT = 4000
THEMES = ("system", "dark", "light")
ZOOMS = (0.9, 1.0, 1.15, 1.3)
ZOOM_LABELS = {0.9: "Small", 1.0: "Normal", 1.15: "Large", 1.3: "Larger"}
SORTS = ("custom", "room", "name")
ALERT_THRESHOLDS = (80, 90, 95)
AUTO_SWITCH_LEVELS = (85, 90, 95, 98)   # same as auto_rule.LEVELS
RETURN_MAIN = ("needed", "reset")       # same as auto_rule.RETURN_WHEN
WEEKLY_LEVELS = (0, 95, 98, 100)        # same as auto_rule.WEEKLY_LEVELS; 0 = off
AG_LIMITS = ("any", "gemini", "other")  # same as antigravity_data.WATCHES: the Gemini limit auto-switch watches
VIEWS = ("focus", "all")                # show only the account in use, or every account
QUIET_HOURS = ("off", "22-7", "23-6", "0-8")
CLOSE_ACTIONS = ("ask", "tray", "quit")
STRIP_PLACES = ("off", "taskbar", "top")
MAIN_PRIORITIES = ("first", "last")     # same as auto_rule.PRIORITIES
PROVIDERS = ("all", "claude", "gemini")           # which accounts the list shows
MAX_MODEL_LEN = 40
MAX_NOTE_LEN = 160
MAX_NOTIFIED = 200


@dataclass(frozen=True)
class AppSettings:
    x: int | None = None
    y: int | None = None
    height: int | None = None
    pinned: bool = False
    on_close: str = "ask"              # closing the window: ask / hide to the tray / quit
    tray_hint_shown: bool = False
    theme: str = "system"
    zoom: float = 1.0
    compact: bool = False
    sort: str = "custom"
    alerts_enabled: bool = True
    alert_threshold: int = 90
    hotkey_enabled: bool = False
    auto_switch: bool = False
    auto_switch_pct: int = 95          # switch when the 5-hour limit reaches this
    main_email: str | None = None      # main account: preferred whenever it has room
    auto_model: str = ""               # model limit name you work with; "" = any model
    return_main: str = "needed"        # "first" mode: back to main when needed / as soon as it resets
    main_priority: str = "first"       # use the main account first, or save it for last
    auto_weekly_pct: int = 100         # also switch when the 7-day limit reaches this; 0 = off
    auto_leave_unknown: bool = False   # switch away when the account in use cannot be read
    view: str = "focus"                # "focus" = only the account in use; "all" = every account
    quiet_hours: str = "off"           # no notification pop-ups between these hours
    signin_browser: bool = False       # sign in with the default browser instead of a pasted code
    taskbar_progress: bool = True      # 5-hour usage as a progress bar on the taskbar button
    tray_number: bool = False          # usage number as the tray icon, instead of the logo
    bubble: bool = False               # small always-on-top usage bubble
    bubble_x: int | None = None
    bubble_y: int | None = None
    strip: str = "off"                 # account in use on the right-most monitor: off / on its taskbar / at the top
    strip_gap: int | None = None       # its distance from the screen's right edge, in pixels
    app_updates: bool = True           # look for new versions of this app on GitHub
    provider: str = "all"              # list Claude accounts, Gemini (Antigravity) accounts or both
    ag_auto_switch: bool = False       # Gemini: move Antigravity to another account when it fills up
    ag_auto_switch_pct: int = 95       # ...when the 5-hour limit reaches this
    ag_auto_limit: str = "any"         # ...of which limit: "any" (the fuller), "gemini" or "other" (Claude and GPT)
    fold_list: bool = True             # with Gemini too: just the In use now card until the window is clicked
    expanded: tuple[str, ...] = field(default_factory=tuple)   # account emails with details open
    order: tuple[str, ...] = field(default_factory=tuple)      # account emails, top first
    notified: tuple[str, ...] = field(default_factory=tuple)   # alert keys already announced
    notes: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # (email, note)

    def with_changes(self, **changes: object) -> AppSettings:
        return replace(self, **changes)

    def toggle_expanded(self, email: str) -> AppSettings:
        key = email.lower()
        current = set(self.expanded)
        current.symmetric_difference_update({key})
        return replace(self, expanded=tuple(sorted(current)))

    def is_expanded(self, email: str) -> bool:
        return email.lower() in self.expanded

    def note_for(self, email: str) -> str:
        key = email.lower()
        return next((text for e, text in self.notes if e == key), "")

    def with_note(self, email: str, text: str) -> AppSettings:
        key, text = email.lower(), " ".join(text.split())[:MAX_NOTE_LEN]
        others = tuple((e, n) for e, n in self.notes if e != key)
        return replace(self, notes=(*others, (key, text)) if text else others)


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXUsageSwap" / "settings.json"


def _int_or_none(value: object, low: int, high: int) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
        return value
    return None


def _choice(value: object, options: tuple, default: object) -> object:
    return value if value in options and not isinstance(value, bool) else default


def _email_list(value: object, keep_order: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    seen: list[str] = []
    for item in value:
        if isinstance(item, str) and item.lower() not in seen:
            seen.append(item.lower())
    return tuple(seen if keep_order else sorted(seen))


def _email(value: object) -> str | None:
    if isinstance(value, str) and "@" in value and len(value) <= 254:
        return value.strip().lower()
    return None


def _model(value: object) -> str:
    if isinstance(value, str) and len(value) <= MAX_MODEL_LEN and all(c.isalnum() or c in " .-" for c in value):
        return value.strip()
    return ""


def _notes(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, dict):
        return ()
    return tuple(sorted(
        (k.lower(), " ".join(v.split())[:MAX_NOTE_LEN])
        for k, v in value.items() if isinstance(k, str) and isinstance(v, str) and v.strip()
    ))


def from_dict(raw: object) -> AppSettings:
    if not isinstance(raw, dict):
        return AppSettings()
    notified = raw.get("notified")
    return AppSettings(
        x=_int_or_none(raw.get("x"), -100_000, 100_000),
        y=_int_or_none(raw.get("y"), -100_000, 100_000),
        height=_int_or_none(raw.get("height"), MIN_HEIGHT, MAX_HEIGHT),
        pinned=raw.get("pinned") is True,
        on_close=_choice(raw.get("on_close"), CLOSE_ACTIONS,
                         "quit" if raw.get("close_to_tray") is False else "ask"),    # close_to_tray: before 1.2
        tray_hint_shown=raw.get("tray_hint_shown") is True,
        theme=_choice(raw.get("theme"), THEMES, "system"),
        zoom=_choice(raw.get("zoom"), ZOOMS, 1.0),
        compact=raw.get("compact") is True,
        sort=_choice(raw.get("sort"), SORTS, "custom"),
        alerts_enabled=raw.get("alerts_enabled") is not False,
        alert_threshold=_choice(raw.get("alert_threshold"), ALERT_THRESHOLDS, 90),
        hotkey_enabled=raw.get("hotkey_enabled") is True,
        auto_switch=raw.get("auto_switch") is True,
        auto_switch_pct=_choice(raw.get("auto_switch_pct"), AUTO_SWITCH_LEVELS, 95),
        main_email=_email(raw.get("main_email")),
        auto_model=_model(raw.get("auto_model")),
        return_main=_choice(raw.get("return_main"), RETURN_MAIN, "needed"),
        main_priority=_choice(raw.get("main_priority"), MAIN_PRIORITIES, "first"),
        auto_weekly_pct=_choice(raw.get("auto_weekly_pct"), WEEKLY_LEVELS, 100),
        auto_leave_unknown=raw.get("auto_leave_unknown") is True,
        view=_choice(raw.get("view"), VIEWS, "focus"),
        quiet_hours=_choice(raw.get("quiet_hours"), QUIET_HOURS, "off"),
        signin_browser=raw.get("signin_browser") is True,
        taskbar_progress=raw.get("taskbar_progress") is not False,
        tray_number=raw.get("tray_number") is True,
        bubble=raw.get("bubble") is True,
        bubble_x=_int_or_none(raw.get("bubble_x"), -100_000, 100_000),
        bubble_y=_int_or_none(raw.get("bubble_y"), -100_000, 100_000),
        strip=_choice(raw.get("strip"), STRIP_PLACES, "off"),
        strip_gap=_int_or_none(raw.get("strip_gap"), 0, 100_000),
        app_updates=raw.get("app_updates") is not False,
        provider=_choice("gemini" if raw.get("provider") == "antigravity" else raw.get("provider"),
                         PROVIDERS, "all"),                                  # "antigravity": before 1.3
        ag_auto_switch=raw.get("ag_auto_switch") is True,
        ag_auto_switch_pct=_choice(raw.get("ag_auto_switch_pct"), AUTO_SWITCH_LEVELS, 95),
        ag_auto_limit=_choice(raw.get("ag_auto_limit"), AG_LIMITS, "any"),
        fold_list=raw.get("fold_list") is not False,
        expanded=_email_list(raw.get("expanded")),
        order=_email_list(raw.get("order"), keep_order=True),
        notified=tuple(n for n in notified if isinstance(n, str))[-MAX_NOTIFIED:] if isinstance(notified, list) else (),
        notes=_notes(raw.get("notes")),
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
    data["notes"] = dict(settings.notes)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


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


def in_quiet_hours(setting: str, hour: int) -> bool:
    """True when `hour` (0-23, local) falls inside a "from-to" quiet window such as "22-7"."""
    if setting not in QUIET_HOURS or setting == "off":
        return False
    start, end = (int(part) for part in setting.split("-"))
    return start <= hour < end if start < end else hour >= start or hour < end
