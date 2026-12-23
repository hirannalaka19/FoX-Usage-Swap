"""Read cswap accounts and usage via `cswap list --json` and normalize them.

Everything here is UI-free so it can be unit tested. Parsed records are frozen
dataclasses; nothing is mutated after construction.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

CSWAP_TIMEOUT_S = 45
CREATE_NO_WINDOW = 0x08000000
_SAFE_ARG = re.compile(r"^[A-Za-z0-9._@+-]+$")

STATUS_TEXT = {
    "ok": "",
    "relogin_required": "Re-login needed",
    "token_expired": "Token expired",
    "rate_limited": "Rate limited",
    "error": "Usage fetch failed",
    "unavailable": "Usage unavailable",
}


SUPPORTED_SCHEMAS = frozenset({1})   # `cswap list --json` schemaVersion values this app was built for
RELOGIN_STATUSES = frozenset({"relogin_required"})
MIN_RECOMMEND_HEADROOM = 5.0
LOGIN_WARN_DAYS = 7


class CswapError(Exception):
    """cswap could not be found, failed, or returned unreadable output."""


@dataclass(frozen=True)
class Window:
    label: str          # "5h", "7d", or a model name such as "Fable"
    kind: str           # "five_hour" | "seven_day" | "scoped"
    pct: float
    resets_at: datetime | None
    expected_pct: float | None = None
    ahead_of_pace: bool | None = None
    will_last: bool | None = None
    runs_out_at: datetime | None = None  # cswap's projected exhaustion


@dataclass(frozen=True)
class Spend:
    used: float
    limit: float
    pct: float
    currency: str


@dataclass(frozen=True)
class Plan:
    label: str   # "Free", "Pro", "Max", "Ultra", "Team", ...
    kind: str    # "pro" | "max" | "ultra" | "team" | "enterprise" | "free" | "lapsed" | "other"


@dataclass(frozen=True)
class Profile:
    """Claude account profile as saved by Claude Code (oauthAccount)."""
    role: str | None = None             # "admin", "user", ...
    organization: str | None = None
    subscribed_since: datetime | None = None
    extra_usage_enabled: bool | None = None


@dataclass(frozen=True)
class CswapSettings:
    """cswap's own per-account settings."""
    priority: int = 0
    threshold: float = 90.0
    threshold_overridden: bool = False
    disabled: bool = False
    folders: tuple[str, ...] = ()


@dataclass(frozen=True)
class Account:
    number: int
    email: str
    alias: str | None
    organization: str
    active: bool
    status: str
    stale: bool                 # True when showing last-known usage
    fetched_at: datetime | None
    windows: tuple[Window, ...]
    spend: Spend | None
    login_expires_at: datetime | None = None
    usage_error: str | None = None      # e.g. "http-403", from cswap
    usage_retry_at: datetime | None = None
    cswap_plan: Plan | None = None       # plan as cswap reports it (cswap 0.30+)
    cswap_disabled: bool = False         # `disabled` in the JSON (cswap disable)
    cswap_threshold: float | None = None  # `threshold` in the JSON (cswap threshold)
    profile: Profile | None = None
    settings: CswapSettings | None = None

    @property
    def plan(self) -> Plan | None:
        return self.cswap_plan

    @property
    def name(self) -> str:
        return self.alias or self.email.split("@")[0]

    @property
    def status_text(self) -> str:
        return STATUS_TEXT.get(self.status, self.status.replace("_", " ").capitalize())

    @property
    def switch_command(self) -> str:
        target = self.alias if self.alias and _SAFE_ARG.match(self.alias) else str(self.number)
        return f"cswap switch {target}"

    @property
    def needs_relogin(self) -> bool:
        return self.status in RELOGIN_STATUSES

    @property
    def has_fable(self) -> bool:
        return any(w.kind == "scoped" and "fable" in w.label.lower() for w in self.windows)


@dataclass(frozen=True)
class Snapshot:
    accounts: tuple[Account, ...]
    taken_at: datetime
    notices: tuple[str, ...] = ()          # format / compatibility warnings


# The tool's name is said only where you have to act on it: it is missing, or too old.
TOOL_NAME = "claude-swap"
MISSING_TOOL = (f"FoX reads and switches Claude accounts with the {TOOL_NAME} tool, and it is not installed. "
                f"Install it with: uv tool install {TOOL_NAME}")


def find_cswap() -> str:
    found = shutil.which("cswap")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "cswap.exe"
    if fallback.exists():
        return str(fallback)
    raise CswapError(MISSING_TOOL)


def run_cswap_list() -> str:
    exe = find_cswap()
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [exe, "list", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CSWAP_TIMEOUT_S,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise CswapError("Reading the accounts took too long.") from exc
    except OSError as exc:
        raise CswapError(f"Could not start the account tool: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise CswapError(detail[-1] if detail else f"The account tool stopped with code {proc.returncode}.")
    return proc.stdout


def load_snapshot() -> Snapshot:
    return parse_snapshot(run_cswap_list())


def parse_snapshot(raw: str, now: datetime | None = None) -> Snapshot:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CswapError("The account list came back in a form the app cannot read.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        raise CswapError("The account list is missing from what the account tool returned.")
    accounts = tuple(
        acct for acct in (parse_account(a) for a in data["accounts"]) if acct is not None
    )
    notices: tuple[str, ...] = ()
    schema = data.get("schemaVersion")
    if schema is not None and schema not in SUPPORTED_SCHEMAS:
        notices = (f"The account data has a newer format (version {schema}). Some details may be missing.",)
    elif len(accounts) < len(data["accounts"]):
        notices = ("Some accounts could not be read.",)
    return Snapshot(accounts=accounts, taken_at=now or datetime.now(timezone.utc), notices=notices)


def parse_account(raw: object) -> Account | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("email"), str):
        return None
    usage = raw.get("usage")
    fetched = raw.get("usageFetchedAt")
    stale = False
    if not isinstance(usage, dict):
        usage = raw.get("lastGoodUsage")
        fetched = raw.get("lastGoodFetchedAt")
        stale = isinstance(usage, dict)
    usage = usage if isinstance(usage, dict) else {}
    number = raw.get("number")
    alias = raw.get("alias")
    return Account(
        number=number if isinstance(number, int) else 0,
        email=raw["email"],
        alias=alias if isinstance(alias, str) and alias.strip() else None,
        organization=str(raw.get("organizationName") or ""),
        active=bool(raw.get("active")),
        status=str(raw.get("usageStatus") or "unknown"),
        stale=stale,
        fetched_at=parse_time(fetched),
        login_expires_at=parse_time(raw.get("loginExpiresAt")),
        usage_error=str(raw["usageError"]) if raw.get("usageError") else None,
        usage_retry_at=parse_time(raw.get("usageRetryAt")),
        cswap_plan=parse_plan(raw.get("plan")),
        cswap_disabled=raw.get("disabled") is True,
        cswap_threshold=float(raw["threshold"]) if _is_number(raw.get("threshold")) else None,
        windows=parse_windows(usage),
        spend=parse_spend(usage.get("spend")),
    )


PLAN_KINDS = (("ultra", "ultra"), ("max", "max"), ("pro", "pro"), ("team", "team"),
              ("enterprise", "enterprise"), ("free", "free"))


MULTIPLIER = re.compile(r"\s*\b(\d+)\s*x\b", re.IGNORECASE)
ULTRA_FROM = 20                        # "Max 20x" is the plan Claude calls Ultra
ULTRA_TIER = "max_20x"


def plan_name(label: str, tier: object = None) -> str:
    """The plan as Claude names it: Free, Pro, Max or Ultra, without a usage multiplier such as "5x" or "20x"."""
    match = MULTIPLIER.search(label)
    is_max = "max" in label.lower()
    if is_max and ((match is not None and int(match.group(1)) >= ULTRA_FROM)
                   or (isinstance(tier, str) and tier.lower().endswith(ULTRA_TIER))):
        return "Ultra"
    return MULTIPLIER.sub("", label).strip() or label


def parse_plan(raw: object) -> Plan | None:
    """cswap's `plan` row field: {"label": "Ultra", "expired": false, ...}."""
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    label = plan_name(" ".join(label.split())[:24], raw.get("tier"))
    if raw.get("expired") is True:
        return Plan("Free (lapsed)", "lapsed")       # the subscription ended
    lower = label.lower()
    kind = next((k for word, k in PLAN_KINDS if word in lower), "other")
    return Plan(label, kind)


def parse_windows(usage: dict) -> tuple[Window, ...]:
    windows: list[Window] = []
    for key, kind, label in (("fiveHour", "five_hour", "5h"), ("sevenDay", "seven_day", "7d")):
        win = _parse_window(usage.get(key), kind, label)
        if win:
            windows.append(win)
    scoped = usage.get("scoped")
    if isinstance(scoped, list):
        for entry in scoped:
            name = entry.get("name") if isinstance(entry, dict) else None
            win = _parse_window(entry, "scoped", name) if isinstance(name, str) else None
            if win:
                windows.append(win)
    return tuple(windows)


def _parse_window(raw: object, kind: str, label: str) -> Window | None:
    if not isinstance(raw, dict) or not _is_number(raw.get("pct")):
        return None
    return Window(
        label=label,
        kind=kind,
        pct=float(raw["pct"]),
        resets_at=parse_time(raw.get("resetsAt")),
        expected_pct=float(raw["expectedPct"]) if _is_number(raw.get("expectedPct")) else None,
        ahead_of_pace=raw.get("aheadOfPace") if isinstance(raw.get("aheadOfPace"), bool) else None,
        will_last=raw.get("willLastToReset") if isinstance(raw.get("willLastToReset"), bool) else None,
        runs_out_at=parse_time(raw.get("projectedExhaustionAt")),
    )


def parse_spend(raw: object) -> Spend | None:
    if not isinstance(raw, dict):
        return None
    if not all(_is_number(raw.get(k)) for k in ("used", "limit", "pct")):
        return None
    return Spend(
        used=float(raw["used"]),
        limit=float(raw["limit"]),
        pct=float(raw["pct"]),
        currency=str(raw.get("currency") or "USD"),
    )


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------- formatting helpers ----------

def format_countdown(target: datetime | None, now: datetime) -> str:
    if target is None:
        return ""
    seconds = int((target - now).total_seconds())
    if seconds <= 0:
        return "reset"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = max(1, rem // 60) if not (days or hours) else rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def format_clock(target: datetime | None, now: datetime) -> str:
    if target is None:
        return ""
    local = target.astimezone()
    if local.date() == now.astimezone().date():
        return local.strftime("%H:%M")
    return f"{local.strftime('%b')} {local.day} {local.strftime('%H:%M')}"


def format_age(then: datetime | None, now: datetime) -> str:
    if then is None:
        return "unknown"
    seconds = max(0, int((now - then).total_seconds()))
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


# ---------- headroom ----------

def effective_pct(window: Window, now: datetime) -> float:
    """Usage that still counts: a window whose reset time passed is back to 0."""
    if window.resets_at is not None and window.resets_at <= now:
        return 0.0
    return window.pct


def headroom(account: Account, now: datetime) -> float | None:
    """Percent left on the tightest window, or None when usage is not trustworthy."""
    if account.status != "ok" or account.stale or not account.windows:
        return None
    return max(0.0, 100.0 - max(effective_pct(w, now) for w in account.windows))


def recommend(accounts: tuple[Account, ...], now: datetime) -> int | None:
    """Slot number of the inactive account with the most headroom, if worth switching to."""
    best: tuple[float, int] | None = None
    for acct in accounts:
        room = headroom(acct, now)
        if acct.active or room is None or room < MIN_RECOMMEND_HEADROOM:
            continue
        if best is None or room > best[0]:
            best = (room, acct.number)
    return best[1] if best else None


def format_moment(target: datetime | None, now: datetime) -> str:
    """'14:05' today, 'Wed 05:05' within a week, else 'Nov 12'."""
    if target is None:
        return ""
    local, today = target.astimezone(), now.astimezone()
    days = (local.date() - today.date()).days
    if days == 0:
        return local.strftime("%H:%M")
    if 0 < days < 7:
        return local.strftime("%a %H:%M")
    return f"{local.strftime('%b')} {local.day}"


def format_until(target: datetime | None, now: datetime) -> tuple[str, str]:
    """Human 'expires' text and a severity: ok | warn | bad | unknown."""
    if target is None:
        return "Login expiry unknown", "unknown"
    seconds = (target - now).total_seconds()
    if seconds <= 0:
        return "Login expired", "bad"
    days = int(seconds // 86400)
    if days >= 2:
        text = f"Login expires in {days} days"
    elif seconds >= 3600:
        text = f"Login expires in {int(seconds // 3600)}h"
    else:
        text = "Login expires within the hour"
    return text, ("warn" if days < LOGIN_WARN_DAYS else "ok")


def format_date(value: datetime | None) -> str:
    if value is None:
        return "—"
    local = value.astimezone()
    return f"{local.strftime('%b')} {local.day}, {local.year}"


@dataclass(frozen=True)
class Problem:
    """Why an account's usage is missing or old, in plain words."""
    title: str
    detail: str
    severity: str        # "bad" (red) | "warn" (amber)
    offer_relogin: bool
    action: str = "Re-login"   # label of the button offered


def _problem_detail(account: Account, now: datetime, lead: str) -> str:
    parts = [lead] if lead else []
    if account.stale and account.fetched_at:
        parts.append(f"numbers from {format_age(account.fetched_at, now)}")
    if account.usage_retry_at and account.usage_retry_at > now:
        parts.append(f"next check {format_moment(account.usage_retry_at, now)}")
    return " · ".join(parts)


def describe_problem(account: Account, now: datetime) -> Problem | None:
    if account.needs_relogin:
        return Problem("Session expired", _problem_detail(account, now, "sign in again"), "bad", True)
    error = (account.usage_error or "").lower()
    if "403" in error:
        return Problem("Claude refused the usage check",
                       _problem_detail(account, now, "error 403 · try Re-login"), "warn", True)
    if "401" in error:
        return Problem("Login rejected", _problem_detail(account, now, "error 401 · try Re-login"), "warn", True)
    if "429" in error:
        return Problem("Usage checks paused", _problem_detail(account, now, "Claude rate limit"), "warn", False)
    if error:
        return Problem("Usage unavailable", _problem_detail(account, now, f"error {error}"), "warn", False)
    if account.status_text:
        return Problem(account.status_text, _problem_detail(account, now, ""), "warn", False)
    if account.stale:
        return Problem("Usage is out of date", _problem_detail(account, now, ""), "warn", False)
    return None
