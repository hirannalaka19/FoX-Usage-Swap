"""Decide which notifications are due. Pure functions; the app delivers them.

Every alert has a key that includes the limit window's reset time (or the login
expiry date), so each one is announced once per cycle, not on every refresh.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from cswap_data import Account, Window, effective_pct, recommend

EXPIRY_ALERT_DAYS = 3
MAX_REMEMBERED = 200
WINDOW_NAMES = {"five_hour": "5-hour", "seven_day": "7-day"}


@dataclass(frozen=True)
class Alert:
    key: str
    message: str


def window_name(window: Window) -> str:
    return WINDOW_NAMES.get(window.kind, f"{window.label} weekly")


def _cycle(window: Window) -> str:
    return window.resets_at.isoformat(timespec="minutes") if window.resets_at else "unknown"


def login_alerts(accounts: tuple[Account, ...], now: datetime) -> list[Alert]:
    alerts: list[Alert] = []
    for acct in accounts:
        expiry = acct.login_expires_at
        if acct.needs_relogin:
            alerts.append(Alert(f"{acct.email}|relogin|{now.date()}",
                                f"{acct.name} needs a re-login. Open the app and press Re-login."))
        elif expiry and 0 < (expiry - now).total_seconds() < EXPIRY_ALERT_DAYS * 86400:
            days = max(1, int((expiry - now).total_seconds() // 86400))
            plural = "s" if days != 1 else ""
            alerts.append(Alert(f"{acct.email}|expiry|{expiry.date()}",
                                f"{acct.name}'s login expires in {days} day{plural}. Re-login from the app to keep it working."))
    return alerts


def _trusted(acct: Account) -> bool:
    return acct.status == "ok" and not acct.stale


def usage_alerts(accounts: tuple[Account, ...], now: datetime, threshold: float) -> list[Alert]:
    """Usage at/over the threshold, and the active account running out."""
    alerts: list[Alert] = []
    best_number = recommend(accounts, now)
    best = next((a for a in accounts if a.number == best_number), None)
    for acct in accounts:
        if not _trusted(acct):
            continue
        for win in acct.windows:
            pct = effective_pct(win, now)
            if acct.active and pct >= 100:
                hint = f" Best next: {best.name}." if best else ""
                alerts.append(Alert(f"{acct.email}|out|{win.label}|{_cycle(win)}",
                                    f"{acct.name} is out of {window_name(win)} usage.{hint}"))
            elif pct >= threshold:
                alerts.append(Alert(f"{acct.email}|high|{win.label}|{_cycle(win)}",
                                    f"{acct.name}: {window_name(win)} usage is at {pct:.0f}%."))
    return alerts


def reset_alerts(previous: tuple[Account, ...], accounts: tuple[Account, ...],
                 now: datetime, threshold: float) -> list[Alert]:
    """A limit that was at/over the threshold has passed its reset time."""
    alerts: list[Alert] = []
    seen: set[str] = set()
    for acct in (*previous, *accounts):
        for win in acct.windows:
            if win.resets_at is None or win.resets_at > now or win.pct < threshold:
                continue
            key = f"{acct.email}|reset|{win.label}|{_cycle(win)}"
            if key not in seen:
                seen.add(key)
                alerts.append(Alert(key, f"{acct.name}'s {window_name(win)} limit has reset."))
    return alerts


def pending(alerts: list[Alert], notified: tuple[str, ...]) -> tuple[list[Alert], tuple[str, ...]]:
    """Alerts not announced yet, plus the updated remembered-keys tuple."""
    known = set(notified)
    fresh: list[Alert] = []
    for alert in alerts:
        if alert.key not in known:
            known.add(alert.key)
            fresh.append(alert)
    if not fresh:
        return [], notified
    remembered = (*notified, *(a.key for a in fresh))[-MAX_REMEMBERED:]
    return fresh, remembered
