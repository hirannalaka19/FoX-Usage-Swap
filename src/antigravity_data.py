"""Antigravity accounts, read through Antigravity Manager's `am` command.

`am list --json` returns every account with its quota, and also its OAuth
tokens. The tokens are dropped the moment the JSON is read: only the fields
named in `parse_account` are kept, and the raw output is never logged, shown
or put in an error message.

`am current` prints a table of the Antigravity hosts (App, IDE, plugin, CLI)
and the account each one is signed in with. A cell can wrap over several
lines, so rows are read between the table's row separators.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from cswap_data import CREATE_NO_WINDOW, Plan, Window, effective_pct, parse_time

AM_TIMEOUT_S = 30
REFRESH_TIMEOUT_S = 90
QUOTA_REFRESH_S = 300            # ask Google for fresh quotas at most every 5 minutes
CREATE_NEW_CONSOLE = 0x00000010
TARGETS = ("all", "app", "ide", "cli", "plugin")
TARGET_LABELS = {"all": "every Antigravity host", "app": "Antigravity App", "ide": "Antigravity IDE",
                 "cli": "Antigravity CLI", "plugin": "Antigravity plugin"}
HOST_NAMES = {"app": "App", "ide": "IDE", "cli": "CLI", "plugin": "Plugin"}
WINDOW_KINDS = {"5h": ("five_hour", "5-hour"), "weekly": ("seven_day", "Weekly")}
DISABLED_SUFFIX = "-disabled"
TIER_PLANS = {"free": ("Free", "gemini_free"), "pro": ("Pro", "gemini_pro"), "ultra": ("Ultra", "gemini_ultra")}
TARGET_RE = re.compile(r"Target:\s*([a-z]+)", re.IGNORECASE)
NO_ACCOUNT = {"", "-", "—", "none"}
MS_EPOCH_FROM = 100_000_000_000   # a larger "seconds" value is really milliseconds


class AmError(Exception):
    """Antigravity Manager could not be run or gave an answer this app cannot read."""


@dataclass(frozen=True)
class Model:
    """A model as Antigravity lists it for one account."""
    name: str                     # what Antigravity shows, e.g. "Gemini 4 Hydrogen (High)"
    pct_left: float               # 0-100
    resets_at: datetime | None
    available: bool               # False: not part of this account's plan


@dataclass(frozen=True)
class Host:
    """One Antigravity program and the account it is signed in with."""
    target: str                   # "app" | "ide" | "plugin" | "cli"
    label: str                    # "Antigravity App (Classic)"
    email: str | None
    running: bool                 # the program is open now
    ready: bool                   # installed and usable (the CLI reports "Ready")

    @property
    def short(self) -> str:
        return HOST_NAMES.get(self.target, self.target.upper())


@dataclass(frozen=True)
class AgAccount:
    id: str
    email: str
    name: str
    plan: Plan | None
    windows: tuple[Window, ...]
    models: tuple[Model, ...]
    disabled: bool = False
    forbidden: bool = False
    updated_at: datetime | None = None
    hosts: tuple[str, ...] = ()   # targets signed in with this account
    stale: bool = False           # read by the card gauges, as for Claude accounts

    @property
    def key(self) -> str:
        return f"ag:{self.email.lower()}"

    @property
    def active(self) -> bool:
        return bool(self.hosts)

    @property
    def usable_models(self) -> tuple[Model, ...]:
        return tuple(m for m in self.models if m.available)

    @property
    def other_models(self) -> tuple[Model, ...]:
        return tuple(m for m in self.models if not m.available)

    @property
    def blocked(self) -> str | None:
        """Why this account cannot be used now, if it cannot."""
        if self.forbidden:
            return "Google refused this account (403)"
        if self.disabled:
            return "Disabled in Antigravity Manager"
        return None

    def switch_command(self, target: str) -> str:
        return f"am switch --target {target} {self.email}"


@dataclass(frozen=True)
class AgState:
    accounts: tuple[AgAccount, ...]
    hosts: tuple[Host, ...]
    taken_at: datetime
    error: str | None = None

    def current_host(self) -> Host | None:
        """The host whose account counts as "in use": a running one first, then a ready one."""
        signed_in = [h for h in self.hosts if h.email]
        return min(signed_in, key=lambda h: (not h.running, not h.ready), default=None)

    def in_use(self) -> AgAccount | None:
        """The managed account the Antigravity program in use is signed in with."""
        host = self.current_host()
        return self.by_email(host.email) if host and host.email else None

    def unmanaged_email(self) -> str | None:
        """Email the program in use is signed in with when Antigravity Manager does not have it."""
        host = self.current_host()
        return host.email if host and host.email and self.by_email(host.email) is None else None

    def by_email(self, email: str) -> AgAccount | None:
        key = email.lower()
        return next((a for a in self.accounts if a.email.lower() == key), None)

    def hosts_of(self, account: AgAccount) -> tuple[Host, ...]:
        key = account.email.lower()
        return tuple(h for h in self.hosts if h.email and h.email.lower() == key)


def room_left(account: AgAccount, now: datetime) -> float | None:
    """Percent left on the account's fullest quota window; None without quota data."""
    if not account.windows:
        return None
    return min(100.0 - effective_pct(w, now) for w in account.windows)


def recommend(state: AgState, now: datetime) -> AgAccount | None:
    """The Gemini account to switch to next: no Antigravity program uses it, usable, most room left."""
    best, best_room = None, 0.0
    for acct in state.accounts:
        room = room_left(acct, now)
        if acct.active or acct.blocked or room is None or room <= best_room:
            continue
        best, best_room = acct, room
    return best


# ----- finding and running am -----
def find_am() -> str | None:
    """am.exe from Antigravity Manager's install folder, or None when it is not installed."""
    places = [Path(os.environ[name]) / "Antigravity Manager" / "am.exe"
              for name in ("LOCALAPPDATA", "ProgramFiles") if os.environ.get(name)]
    return next((str(p) for p in places if p.is_file()), None)


def run_am(args: list[str], timeout: float = AM_TIMEOUT_S) -> str:
    """Run am and return its output. Errors never carry the output: it can hold tokens."""
    exe = find_am()
    if exe is None:
        raise AmError("Antigravity Manager is not installed.")
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    env = {**os.environ, "NO_COLOR": "1", "COLUMNS": "400"}
    try:
        proc = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=flags, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise AmError(f"Antigravity Manager took too long to answer `am {args[0]}`.") from exc
    except OSError as exc:
        raise AmError(f"Could not run Antigravity Manager: {exc.strerror or exc}") from exc
    if proc.returncode != 0:
        raise AmError(f"`am {args[0]}` failed (exit code {proc.returncode}).")
    return proc.stdout


# ----- am list --json -----
def parse_plan(tier: object) -> Plan | None:
    if not isinstance(tier, str) or not tier.strip():
        return None
    found = TIER_PLANS.get(tier.strip().lower())
    return Plan(*found) if found else Plan(tier.strip().title(), "gemini_other")


def parse_windows(groups: object) -> tuple[Window, ...]:
    """Quota buckets as usage windows: 5-hour first, then weekly."""
    windows: dict[str, Window] = {}
    for group in groups if isinstance(groups, list) else ():
        buckets = group.get("buckets") if isinstance(group, dict) else None
        for bucket in buckets if isinstance(buckets, list) else ():
            if not isinstance(bucket, dict):
                continue
            kind_label = WINDOW_KINDS.get(str(bucket.get("window", "")).lower())
            left = bucket.get("remaining_fraction")
            if kind_label is None or not isinstance(left, (int, float)) or isinstance(left, bool):
                continue
            kind, label = kind_label
            used = round(max(0.0, min(1.0, 1.0 - float(left))) * 100.0, 1)
            current = windows.get(kind)
            if current is None or used > current.pct:      # several groups: the fullest one counts
                windows[kind] = Window(label, kind, used, parse_time(bucket.get("reset_time")))
    return tuple(windows[k] for k in ("five_hour", "seven_day") if k in windows)


def parse_models(raw: object) -> tuple[Model, ...]:
    """Models by the name Antigravity shows. Internal models (no shown name) are left out;
    variants that share a shown name are one model, with the lowest remaining quota."""
    found: dict[str, Model] = {}
    for item in raw if isinstance(raw, list) else ():
        if not isinstance(item, dict):
            continue
        shown, name = item.get("display_name"), str(item.get("name", ""))
        if not isinstance(shown, str) or not shown.strip():
            continue
        pct = item.get("percentage")
        pct = float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else 0.0
        model = Model(shown.strip(), max(0.0, min(100.0, pct)), parse_time(item.get("reset_time")),
                      not name.endswith(DISABLED_SUFFIX))
        before = found.get(model.name)
        if before is None:
            found[model.name] = model
        else:
            available = before.available or model.available
            lowest = min((m for m in (before, model) if m.available == available), key=lambda m: m.pct_left)
            found[model.name] = Model(model.name, lowest.pct_left, lowest.resets_at, available)
    return tuple(sorted(found.values(), key=lambda m: (not m.available, m.name.lower())))


def parse_epoch(value: object) -> datetime | None:
    """Seconds (or milliseconds) since 1970; None for anything else."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    seconds = value / 1000 if value >= MS_EPOCH_FROM else value
    try:
        return datetime.fromtimestamp(seconds, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def parse_account(raw: object) -> AgAccount | None:
    """One account, keeping only what the app shows. Tokens and device data are never read."""
    if not isinstance(raw, dict):
        return None
    email, ident = raw.get("email"), raw.get("id")
    if not isinstance(email, str) or "@" not in email or not isinstance(ident, str):
        return None
    quota = raw.get("quota") if isinstance(raw.get("quota"), dict) else {}
    name = raw.get("name") if isinstance(raw.get("name"), str) and raw.get("name").strip() else email.split("@")[0]
    return AgAccount(
        id=ident, email=email.strip(), name=name.strip(),
        plan=parse_plan(quota.get("subscription_tier")),
        windows=parse_windows(quota.get("quota_groups")),
        models=parse_models(quota.get("models")),
        disabled=raw.get("disabled") is True or raw.get("banned") is True,
        forbidden=quota.get("is_forbidden") is True or raw.get("validation_blocked") is True,
        updated_at=parse_epoch(quota.get("last_updated")),
    )


def parse_accounts(text: str) -> tuple[AgAccount, ...]:
    try:
        data = json.loads(text)
    except ValueError:
        raise AmError("Antigravity Manager's account list could not be read.") from None
    rows = data if isinstance(data, list) else data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise AmError("Antigravity Manager's account list has an unknown shape.")
    accounts: dict[str, AgAccount] = {}
    for row in rows:
        try:
            acct = parse_account(row)
        except (TypeError, ValueError, AttributeError):
            acct = None                 # one odd record must not hide the others
        if acct is not None:
            accounts.setdefault(acct.email.lower(), acct)
    del data, rows                  # the parsed JSON holds tokens: let it go at once
    return tuple(accounts.values())


# ----- am current -----
def _table_rows(text: str) -> list[list[str]]:
    """Cells of each row of a box-drawn table, joining lines of wrapped cells."""
    rows: list[list[list[str]]] = []
    current: list[list[str]] | None = None
    for line in text.splitlines():
        line = line.strip()
        if line[:1] in ("├", "╞", "╰", "╭", "┌", "└", "+"):
            if current is not None:
                rows.append(current)
            current = None
            continue
        if not line.startswith(("│", "|")):
            continue
        cells = [c.strip() for c in re.split(r"[┆│|]", line.strip("│|"))]
        if current is None:
            current = [[] for _ in cells]
        for i, cell in enumerate(cells[:len(current)]):
            if cell:
                current[i].append(cell)
    if current is not None:
        rows.append(current)
    return [[" ".join(parts) for parts in row] for row in rows]


def parse_hosts(text: str) -> tuple[Host, ...]:
    hosts: list[Host] = []
    for cells in _table_rows(text):
        if len(cells) < 4:
            continue
        label, account, running, description = cells[:4]
        match = TARGET_RE.search(description)
        if match is None:
            continue                       # the header row, or something this app does not know
        email = account.replace(" ", "")
        state = re.findall(r"[a-z]+", running.lower())[:1]       # "🟢 Yes (v2.38.0)" -> ["yes"]
        hosts.append(Host(
            target=match.group(1).lower(), label=label,
            email=email if email.lower() not in NO_ACCOUNT and "@" in email else None,
            running=state == ["yes"], ready=state in (["yes"], ["ready"]),
        ))
    return tuple(hosts)


# ----- loading -----
def with_hosts(accounts: tuple[AgAccount, ...], hosts: tuple[Host, ...]) -> tuple[AgAccount, ...]:
    """Each account with the hosts signed in with it."""
    def hosts_for(acct: AgAccount) -> tuple[str, ...]:
        return tuple(h.target for h in hosts if h.email and h.email.lower() == acct.email.lower())
    return tuple(replace(acct, hosts=hosts_for(acct)) for acct in accounts)


@dataclass
class Loader:
    """Reads Antigravity accounts; asks am to fetch fresh quotas every few minutes."""
    run: Callable[..., str] = run_am
    clock: Callable[[], float] = time.monotonic
    refresh_every: float = QUOTA_REFRESH_S
    installed: Callable[[], bool] = lambda: find_am() is not None
    _refreshed_at: float | None = field(default=None, init=False)

    def __call__(self) -> AgState | None:
        """None when Antigravity Manager is not installed: the app then shows no Antigravity at all."""
        if not self.installed():
            return None
        now = datetime.now(timezone.utc)
        notes: list[str] = []
        if self._refreshed_at is None or self.clock() - self._refreshed_at >= self.refresh_every:
            self._refreshed_at = self.clock()
            try:
                self.run(["refresh"], timeout=REFRESH_TIMEOUT_S)
            except AmError as exc:
                notes.append(str(exc))       # the saved quotas are still shown
        try:
            accounts = parse_accounts(self.run(["list", "--json"]))
            current = self.run(["current"])
        except AmError as exc:
            return AgState((), (), now, str(exc))
        hosts = parse_hosts(current)
        if not hosts and current.strip():
            notes.append("Could not tell which account Antigravity uses (unknown `am current` output).")
        return AgState(with_hosts(accounts, hosts), hosts, now, notes[0] if notes else None)


def start_login() -> subprocess.Popen:
    """Console window running `am login`: Google sign-in in the browser; am saves the account."""
    exe = find_am()
    if exe is None:
        raise AmError("Antigravity Manager is not installed.")
    try:
        return subprocess.Popen([exe, "login"], cwd=str(Path.home()), creationflags=CREATE_NEW_CONSOLE)
    except OSError as exc:
        raise AmError(f"Could not open the sign-in window: {exc.strerror or exc}") from exc


def delete(account: AgAccount, run: Callable[..., str] = run_am) -> None:
    """`am delete <id>`: Antigravity Manager forgets the account and its saved login."""
    if not account.id or account.id.startswith("-"):
        raise AmError("This Gemini account has an id am cannot take.")
    run(["delete", account.id])


def switch(account: AgAccount, target: str, run: Callable[..., str] = run_am) -> None:
    """`am switch --target <target> <id>`; raises AmError when it fails."""
    if target not in TARGETS:
        raise AmError(f"Unknown Antigravity target: {target}")
    if not account.id or account.id.startswith("-"):
        raise AmError("This Antigravity account has an id am cannot take.")
    run(["switch", "--target", target, account.id])
