"""Gemini accounts: the Google accounts Antigravity signs in with.

These used to be read through Antigravity Manager's `am` command. They now work
without it: accounts come from FoX's own store (`gemini_store`), seeded from any
accounts the manager left behind and from whichever account Antigravity itself
is signed in with. Fresh quota is read straight from Google's Cloud Code API
(`gemini_api`), the same endpoints Antigravity uses.

An account has a limit per kind of model (Google keeps one for the Gemini models
and one for the Claude and GPT models), each with a 5-hour and a weekly window.
Both are kept (`AgAccount.groups`); `watched_windows` gives the windows that count
for the limit the user has auto-switch watch.

Tokens live only in the store, so switching and quota refresh work. They are
never logged, shown or put in an error message. A store record has the shape the
manager's `am list --json` produced, so every `parse_*` function below reads both.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

import antigravity_login
import error_log
import gemini_api
import gemini_check
import gemini_store
from cswap_data import Plan, Window, effective_pct, parse_time

QUOTA_REFRESH_S = 300            # ask Google for every account's quota at most every 5 minutes
IN_USE_REFRESH_S = 55            # ...and for the limits of the account in use about every minute
WATCH_ANY, WATCH_GEMINI, WATCH_OTHER = "any", "gemini", "other"    # which limit counts (a QuotaGroup's kind)
WATCHES = (WATCH_ANY, WATCH_GEMINI, WATCH_OTHER)
PREFER_ROOM = 5.0                # an account that needs a new sign-in is named only when no other has this much room
TARGETS = ("all", "app", "ide", "cli", "plugin")
TARGET_LABELS = {"all": "every Antigravity host", "app": "Antigravity App", "ide": "Antigravity IDE",
                 "cli": "Antigravity CLI", "plugin": "Antigravity plugin"}
HOST_NAMES = {"app": "App", "ide": "IDE", "cli": "CLI", "plugin": "Plugin"}
SWITCHABLE = ("app", "cli")      # app: Antigravity's own login (antigravity_login); cli: ~/.gemini
WINDOW_KINDS = {"5h": ("five_hour", "5-hour"), "weekly": ("seven_day", "Weekly")}
DISABLED_SUFFIX = "-disabled"
TIER_PLANS = {"free": ("Free", "gemini_free"), "pro": ("Pro", "gemini_pro"), "ultra": ("Ultra", "gemini_ultra")}
TARGET_RE = re.compile(r"Target:\s*([a-z]+)", re.IGNORECASE)
NO_ACCOUNT = {"", "-", "—", "none"}
MS_EPOCH_FROM = 100_000_000_000   # a larger "seconds" value is really milliseconds


class AmError(Exception):
    """A Gemini account could not be read or changed."""


@dataclass(frozen=True)
class Model:
    """A model as Antigravity lists it for one account."""
    name: str                     # what Antigravity shows, e.g. "Gemini 4 Hydrogen (High)"
    pct_left: float | None        # 0-100 of the model's own limit; None: Google reports none for it
    resets_at: datetime | None
    available: bool               # False: not part of this account's plan


@dataclass(frozen=True)
class QuotaGroup:
    """One of an account's limits, as Google names it ("Gemini Models"), with its windows."""
    name: str
    kind: str                     # WATCH_GEMINI | WATCH_OTHER
    windows: tuple[Window, ...]   # 5-hour first, then weekly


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
    windows: tuple[Window, ...]   # the fullest window of each kind over all its limits
    models: tuple[Model, ...]
    groups: tuple[QuotaGroup, ...] = ()
    needs_sign_in: bool = False   # no login FoX has for it has the permission Antigravity now asks for
    disabled: bool = False
    forbidden: bool = False
    forbidden_reason: str = ""    # Google's reason, put plainly ("" when it gave none)
    verify_url: str | None = None # Google's page to verify the account, when it asks for that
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
            return self.forbidden_reason or gemini_api.FORBIDDEN_DEFAULT
        if self.disabled:
            return "Disabled"
        return None

    def switch_command(self, target: str) -> str:
        return self.email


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
        """The account the Antigravity program in use is signed in with (the app before the CLI)."""
        host = self.current_host()
        return self.by_email(host.email) if host and host.email else None

    def unmanaged_email(self) -> str | None:
        """Email the program in use is signed in with when FoX's list does not have it."""
        host = self.current_host()
        return host.email if host and host.email and self.by_email(host.email) is None else None

    def by_email(self, email: str) -> AgAccount | None:
        key = email.lower()
        return next((a for a in self.accounts if a.email.lower() == key), None)

    def hosts_of(self, account: AgAccount) -> tuple[Host, ...]:
        key = account.email.lower()
        return tuple(h for h in self.hosts if h.email and h.email.lower() == key)


def _fullest(windows: Iterable[Window]) -> tuple[Window, ...]:
    """One window of each kind, the fullest one: 5-hour first, then weekly."""
    found: dict[str, Window] = {}
    for window in windows:
        current = found.get(window.kind)
        if current is None or window.pct > current.pct:
            found[window.kind] = window
    return tuple(found[kind] for kind in ("five_hour", "seven_day") if kind in found)


def watched_windows(account: AgAccount, watch: str = WATCH_ANY) -> tuple[Window, ...]:
    """The windows that count: those of one kind of limit, or the fullest of each when any limit is
    watched or the account has no limit of that kind."""
    chosen = [group for group in account.groups if group.kind == watch]
    return _fullest(w for group in chosen for w in group.windows) if chosen else account.windows


def room_left(account: AgAccount, now: datetime, watch: str = WATCH_ANY) -> float | None:
    """Percent left on the fullest window that counts; None without quota data."""
    windows = watched_windows(account, watch)
    if not windows:
        return None
    return min(100.0 - effective_pct(w, now) for w in windows)


def prefer_ready(pool: list[tuple[float, AgAccount]]) -> AgAccount | None:
    """Of (room left, account) pairs the account with the most room. One that needs a new sign-in is
    taken only when no other account has real room (PREFER_ROOM)."""
    ready = [(room, acct) for room, acct in pool if not acct.needs_sign_in and room >= PREFER_ROOM]
    best = max(ready or pool, key=lambda pair: pair[0], default=None)
    return best[1] if best is not None else None


def recommend(state: AgState, now: datetime, watch: str = WATCH_ANY) -> AgAccount | None:
    """The Gemini account to switch to next: no Antigravity program uses it, usable, most room left on
    the watched limit (see prefer_ready for accounts that need a new sign-in)."""
    pool: list[tuple[float, AgAccount]] = []
    for acct in state.accounts:
        room = room_left(acct, now, watch)
        if not acct.active and not acct.blocked and room is not None and room > 0.0:
            pool.append((room, acct))
    return prefer_ready(pool)


def model_left(model: Model, now: datetime) -> float | None:
    """Percent left on a model's own limit now: full again once its reset time has passed. None when
    Google reports no limit for the model."""
    if model.pct_left is None:
        return None
    if model.resets_at is not None and model.resets_at <= now:
        return 100.0
    return model.pct_left


# ----- account records -----
def parse_plan(tier: object) -> Plan | None:
    if not isinstance(tier, str) or not tier.strip():
        return None
    found = TIER_PLANS.get(tier.strip().lower())
    return Plan(*found) if found else Plan(tier.strip().title(), "gemini_other")


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _bucket_window(bucket: object) -> Window | None:
    """A quota bucket as a usage window; None for one this app does not know or that has no number."""
    if not isinstance(bucket, dict):
        return None
    kind_label = WINDOW_KINDS.get(str(bucket.get("window", "")).lower())
    left = bucket.get("remaining_fraction")
    if kind_label is None or not _is_number(left):
        return None
    kind, label = kind_label
    used = round(max(0.0, min(1.0, 1.0 - float(left))) * 100.0, 1)
    return Window(label, kind, used, parse_time(bucket.get("reset_time")))


def _group_kind(name: str, buckets: list) -> str:
    """Which models a limit is for: Google's own (Gemini) or the others (Claude and GPT)."""
    ids = [str(bucket.get("bucket_id") or "").lower() for bucket in buckets if isinstance(bucket, dict)]
    gemini = "gemini" in name.lower() or any(ident.startswith("gemini") for ident in ids)
    return WATCH_GEMINI if gemini else WATCH_OTHER


def parse_groups(raw: object) -> tuple[QuotaGroup, ...]:
    """Each of the account's limits with its windows; a limit without a usable window is left out."""
    groups: list[QuotaGroup] = []
    for index, group in enumerate(raw if isinstance(raw, list) else (), start=1):
        buckets = group.get("buckets") if isinstance(group, dict) else None
        if not isinstance(buckets, list):
            continue
        windows = _fullest(w for w in map(_bucket_window, buckets) if w is not None)
        if not windows:
            continue
        shown = group.get("display_name")
        name = shown.strip() if isinstance(shown, str) and shown.strip() else f"Limit {index}"
        groups.append(QuotaGroup(name, _group_kind(name, buckets), windows))
    return tuple(groups)


def parse_windows(groups: object) -> tuple[Window, ...]:
    """Quota buckets as usage windows, the fullest of each kind over every limit: 5-hour, then weekly."""
    return _fullest(w for group in parse_groups(groups) for w in group.windows)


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
        left = max(0.0, min(100.0, float(pct))) if _is_number(pct) else None
        model = Model(shown.strip(), left, parse_time(item.get("reset_time")), not name.endswith(DISABLED_SUFFIX))
        before = found.get(model.name)
        if before is None:
            found[model.name] = model
        else:
            available = before.available or model.available
            same = [m for m in (before, model) if m.available == available]
            numbered = [m for m in same if m.pct_left is not None]
            lowest = min(numbered, key=lambda m: m.pct_left) if numbered else same[0]
            found[model.name] = Model(model.name, lowest.pct_left, lowest.resets_at, available)
    return tuple(sorted(found.values(), key=lambda m: (not m.available, m.name.lower())))


def _needs_sign_in(raw: dict) -> bool:
    """No login FoX has for the account was renewed with the permission Antigravity's own sign-in now
    asks for (see gemini_api.AICODE_SCOPE). False while no login's permissions are known."""
    others = raw.get("other_logins")
    logins = [raw.get("token"), *(others if isinstance(others, list) else ())]
    known = [login["scope"] for login in logins
             if isinstance(login, dict) and isinstance(login.get("scope"), str) and login["scope"].strip()]
    return bool(known) and not any(gemini_api.AICODE_SCOPE in scope.split() for scope in known)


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
    """One account, keeping only what the app shows. Tokens and device data are never kept: of a
    login, only what it may do is looked at."""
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
        groups=parse_groups(quota.get("quota_groups")),
        needs_sign_in=_needs_sign_in(raw),
        disabled=raw.get("disabled") is True or raw.get("banned") is True,
        forbidden=quota.get("is_forbidden") is True or raw.get("validation_blocked") is True,
        forbidden_reason=quota.get("forbidden_reason") if isinstance(quota.get("forbidden_reason"), str) else "",
        verify_url=gemini_api.verify_url(quota["verify_url"]) if isinstance(quota.get("verify_url"), str) else None,
        updated_at=parse_epoch(quota.get("last_updated")),
    )


def parse_accounts(text: str) -> tuple[AgAccount, ...]:
    try:
        data = json.loads(text)
    except ValueError:
        raise AmError("The Gemini account list could not be read.") from None
    rows = data if isinstance(data, list) else data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise AmError("The Gemini account list has an unknown shape.")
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


# ----- which account Antigravity is signed in with (box-table parser, used in tests) -----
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


refresh_quota = gemini_check.refresh_quota       # one full check of one account, kept under its old name


def _masked(email: object) -> str:
    """'ab…@example.com' for the log: enough to tell accounts apart, not the whole address."""
    if not isinstance(email, str) or "@" not in email:
        return "an account"
    name, domain = email.split("@", 1)
    return f"{name[:2]}…@{domain}"


def _hosts_for(app_email: str | None, cli_email: str | None, running: bool,
               unified: bool = False) -> tuple[Host, ...]:
    """The Antigravity app and CLI with the accounts they are signed in with; the app first,
    so the account it uses counts as the one in use. With a unified session the app's sign-in
    is the only one: the ~/.gemini login is then left over and not shown."""
    if unified and app_email:
        cli_email = None
    hosts = []
    if app_email:
        hosts.append(Host(target="app", label="Antigravity App", email=app_email, running=running, ready=True))
    if cli_email:
        hosts.append(Host(target="cli", label="Antigravity CLI", email=cli_email, running=False, ready=True))
    return tuple(hosts)


def _record_named(records: list[dict], email: str) -> dict | None:
    key = email.strip().lower()
    return next((r for r in records if isinstance(r, dict) and isinstance(r.get("email"), str)
                 and r["email"].strip().lower() == key), None)


def _saved_quota(record: dict) -> dict:
    """The quota a record holds, without the time it was read."""
    quota = record.get("quota") if isinstance(record.get("quota"), dict) else {}
    return {key: value for key, value in quota.items() if key != "last_updated"}


@dataclass
class Loader:
    """Reads Gemini accounts from the store and keeps their quota fresh from Google: every account in
    full every few minutes, and the limits of the account in use about every minute (one request).

    The store-backed defaults call through `gemini_store` at run time (not import time) so tests
    can redirect the store and installed-check cleanly; tests also inject these directly."""
    records: Callable[[], list[dict]] = lambda: gemini_store.load_records()
    active: Callable[[], str | None] = lambda: gemini_store.active_email()
    app_active: Callable[[], str | None] = lambda: gemini_store.app_email()
    unified: Callable[[], bool] = lambda: gemini_store.unified_session()
    running: Callable[[], bool] = lambda: gemini_store.antigravity_running()
    refresh: Callable[[dict], dict | None] | None = None                 # the full check; None: gemini_check's
    refresh_limits: Callable[[dict], list[dict] | None] | None = None    # the quick one; None with a given `refresh`: off
    save_quota: Callable[[str, dict], None] = lambda email, quota: gemini_store.save_quota(email, quota)
    installed: Callable[[], bool] = lambda: gemini_store.antigravity_installed()
    clock: Callable[[], float] = time.monotonic
    refresh_every: float = QUOTA_REFRESH_S
    in_use_every: float = IN_USE_REFRESH_S
    _refreshed_at: float | None = field(default=None, init=False)
    _checked_at: float | None = field(default=None, init=False)          # last check of the account in use, of either kind
    _quick_paused: bool = field(default=False, init=False)               # Google refused the quick check

    def __post_init__(self) -> None:
        if self.refresh is None:
            checker = gemini_check.QuotaChecker()
            self.refresh = checker.full
            self.refresh_limits = self.refresh_limits or checker.limits

    def __call__(self) -> AgState | None:
        """None when Antigravity is not installed: the app then shows no Gemini accounts at all."""
        if not self.installed():
            return None
        now = datetime.now(timezone.utc)
        records = self.records()
        hosts = _hosts_for(self.app_active(), self.active(), self.running(), self.unified())
        in_use = AgState((), hosts, now).current_host()
        note = self._maybe_refresh(records, in_use.email if in_use is not None else None)
        try:
            accounts = parse_accounts(json.dumps(records))
        except AmError as exc:
            return AgState((), (), now, str(exc))
        return AgState(with_hosts(accounts, hosts), hosts, now, note)

    def _maybe_refresh(self, records: list[dict], in_use: str | None = None) -> str | None:
        """Pull fresh quota from Google when it is due: for every account, or else only the limits of
        the account in use. Cached quota is kept on failure."""
        if self._refreshed_at is None or self.clock() - self._refreshed_at >= self.refresh_every:
            return self._refresh_all(records)
        self._quick_check(records, in_use)
        return None

    def _keep(self, record: dict, email: str, quota: dict) -> None:
        record["quota"] = {**quota, "last_updated": int(time.time())}
        self.save_quota(email, quota)

    def _refresh_all(self, records: list[dict]) -> str | None:
        self._refreshed_at = self._checked_at = self.clock()
        self._quick_paused = False
        failed = 0
        for record in records:
            email = record.get("email") if isinstance(record, dict) else None
            try:
                quota = self.refresh(record)
            except gemini_api.GeminiApiError as exc:
                failed += 1
                error_log.write(f"Gemini quota refresh failed for {_masked(email)}: {exc}")
                continue
            if quota is not None and isinstance(email, str):
                models = _saved_quota(record).get("models")
                if "models" not in quota and isinstance(models, list):
                    quota = {**quota, "models": models}          # Google sent no list this time
                self._keep(record, email, quota)
        if failed:
            return "Could not refresh some Gemini quotas from Google; showing the last known numbers."
        return None

    def _quick_check(self, records: list[dict], in_use: str | None) -> None:
        """Between full checks: the limits of the account in use, at most once a minute. When Google
        refuses, the quick checks stop until the next full one, so it is not asked again and again."""
        if self.refresh_limits is None or self._quick_paused or not in_use:
            return
        if self._checked_at is not None and self.clock() - self._checked_at < self.in_use_every:
            return
        record = _record_named(records, in_use)
        if record is None:
            return
        self._checked_at = self.clock()
        try:
            groups = self.refresh_limits(record)
        except gemini_api.GeminiApiError as exc:
            self._quick_paused = True
            error_log.write(f"Gemini quick check paused for {_masked(record['email'])} until the next full one: {exc}")
            return
        if groups is not None:
            self._keep(record, record["email"], {**_saved_quota(record), "quota_groups": groups})


def start_login() -> None:
    """Open Antigravity so the user can add an account by signing in there; FoX then picks it up."""
    open_antigravity()


def open_antigravity() -> None:
    """Start the Antigravity app. Raises AmError when it is not installed or will not start."""
    import os
    import subprocess
    from pathlib import Path
    local = os.environ.get("LOCALAPPDATA")
    exe = Path(local) / "Programs" / "antigravity" / "Antigravity.exe" if local else None
    if exe is None or not exe.is_file():
        raise AmError("Antigravity is not installed. Install it and sign in to add a Gemini account.")
    try:
        subprocess.Popen([str(exe)], cwd=str(Path.home()))
    except OSError as exc:
        raise AmError(f"Could not open Antigravity: {exc.strerror or exc}") from exc


def delete(account: AgAccount, forget: Callable[[str], None] = gemini_store.delete_record) -> None:
    """Forget the account (drops FoX's copy; does not sign Antigravity out)."""
    if not account.email or "@" not in account.email:
        raise AmError("This Gemini account has no email to remove.")
    forget(account.email)


def _complete(renewed: gemini_api.Renewed) -> bool:
    """The login has the newest permission Antigravity's own sign-in asks for."""
    return gemini_api.AICODE_SCOPE in renewed.scope.split()


def _working_login(record: dict, email: str, refresh_token, candidates, adopt, note) -> tuple[dict, gemini_api.Renewed]:
    """The account's login to give Antigravity, renewed by Google: the first complete one, or else the
    first that Google renews. Antigravity can sign an account out to renew a login that is not complete.
    What Google says each login may do is noted with it."""
    tokens = candidates(record)
    if not tokens:
        raise AmError("This account has no saved login. Add it again with + and Sign in with Google.")
    last: Exception | None = None
    best: tuple[dict, gemini_api.Renewed] | None = None
    for token in tokens:
        try:
            renewed = refresh_token(token["refresh_token"])
        except gemini_api.GeminiApiError as exc:
            last = exc
            continue
        if renewed.scope:
            note(email, token["refresh_token"], renewed.scope)
        if _complete(renewed):
            best = (token, renewed)
            break
        best = best or (token, renewed)
    if best is None:
        raise AmError(str(last))
    if best[0] is not tokens[0]:
        adopt(email, best[0])
    return best


def switch(account: AgAccount, target: str = "app", *, refresh_token=None, record_for=None, apply=None,
           apply_app=None, candidates=None, adopt=None, note=None) -> bool:
    """Sign Antigravity in with this account. "app": rewrite Antigravity's own login, which the app and
    its command line share (while it is open, only a version that follows it: see antigravity_live).
    Otherwise: write it into ~/.gemini for a standalone Antigravity CLI. True when Antigravity may ask
    this account to sign in once more, because its login lacks a permission Antigravity now asks for."""
    refresh_token = refresh_token or gemini_api.refresh_access_token
    record_for = record_for or gemini_store.record_for
    apply = apply or gemini_store.apply_switch
    if target not in TARGETS:
        raise AmError(f"Unknown Antigravity target: {target}")
    if not account.email or "@" not in account.email:
        raise AmError("This Gemini account has no email to switch to.")
    record = record_for(account.email)
    if not isinstance(record, dict):
        raise AmError("This Gemini account is no longer in the store.")
    if target == "app":
        login, renewed = _working_login(record, account.email, refresh_token,
                                        candidates or gemini_store.login_candidates,
                                        adopt or gemini_store.adopt_token, note or gemini_store.note_scope)
        try:
            (apply_app or antigravity_login.switch_app)(account.email, renewed.access_token,
                                                        login["refresh_token"], renewed.expires_in)
        except antigravity_login.AppLoginError as exc:
            raise AmError(str(exc)) from None
        return bool(renewed.scope) and not _complete(renewed)
    token = record.get("token") if isinstance(record.get("token"), dict) else {}
    saved = token.get("refresh_token")
    if not isinstance(saved, str) or not saved:
        raise AmError("This account has no saved login. Sign into it once inside Antigravity.")
    try:
        renewed = refresh_token(saved)
    except gemini_api.GeminiApiError as exc:
        raise AmError(str(exc)) from None
    apply(account.email, renewed.access_token, int(time.time()) + renewed.expires_in)
    return False
