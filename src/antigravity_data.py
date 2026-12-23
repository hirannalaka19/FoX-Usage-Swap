"""Gemini accounts: the Google accounts Antigravity signs in with.

These used to be read through Antigravity Manager's `am` command. They now work
without it: accounts come from FoX's own store (`gemini_store`), seeded from any
accounts the manager left behind and from whichever account Antigravity itself
is signed in with. Fresh quota is read straight from Google's Cloud Code API
(`gemini_api`), the same endpoints Antigravity uses.

Tokens live only in the store, so switching and quota refresh work. They are
never logged, shown or put in an error message. The data model and every
`parse_*` function below are unchanged: a store record has the same shape the
manager's `am list --json` produced.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

import antigravity_login
import error_log
import gemini_api
import gemini_store
from cswap_data import Plan, Window, effective_pct, parse_time

QUOTA_REFRESH_S = 300            # ask Google for fresh quotas at most every 5 minutes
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


# ----- account records -----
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


def refresh_quota(record: dict,
                  candidates: Callable[[dict], list[dict]] | None = None,
                  adopt: Callable[[str, dict], None] | None = None,
                  refresh_token: Callable[[str], gemini_api.Renewed] | None = None,
                  fetch: Callable[..., dict] | None = None) -> dict | None:
    """Fetch fresh quota for one stored account from Google. None when it has no saved login.

    Every login known for the account is tried, the stored one first; when another one is the one
    Google accepts it becomes the stored login. Raises the last GeminiApiError when none works."""
    candidates = candidates or gemini_store.login_candidates
    adopt = adopt or gemini_store.adopt_token
    refresh_token = refresh_token or gemini_api.refresh_access_token
    fetch = fetch or gemini_api.fetch_quota
    logins = candidates(record)
    last: gemini_api.GeminiApiError | None = None
    for index, token in enumerate(logins):
        try:
            access = refresh_token(token["refresh_token"]).access_token
        except gemini_api.GeminiApiError as exc:
            last = exc
            continue
        email = record.get("email") if isinstance(record, dict) else None
        if index > 0 and isinstance(email, str):
            adopt(email, token)
        project = token.get("project_id")
        return fetch(access, project=project if isinstance(project, str) and project else None)
    if last is not None:
        raise last
    return None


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


@dataclass
class Loader:
    """Reads Gemini accounts from the store; refreshes their quota from Google every few minutes.

    The store-backed defaults call through `gemini_store` at run time (not import time) so tests
    can redirect the store and installed-check cleanly; tests also inject these directly."""
    records: Callable[[], list[dict]] = lambda: gemini_store.load_records()
    active: Callable[[], str | None] = lambda: gemini_store.active_email()
    app_active: Callable[[], str | None] = lambda: gemini_store.app_email()
    unified: Callable[[], bool] = lambda: gemini_store.unified_session()
    running: Callable[[], bool] = lambda: gemini_store.antigravity_running()
    refresh: Callable[[dict], dict | None] = refresh_quota
    save_quota: Callable[[str, dict], None] = lambda email, quota: gemini_store.save_quota(email, quota)
    installed: Callable[[], bool] = lambda: gemini_store.antigravity_installed()
    clock: Callable[[], float] = time.monotonic
    refresh_every: float = QUOTA_REFRESH_S
    _refreshed_at: float | None = field(default=None, init=False)

    def __call__(self) -> AgState | None:
        """None when Antigravity is not installed: the app then shows no Gemini accounts at all."""
        if not self.installed():
            return None
        now = datetime.now(timezone.utc)
        records = self.records()
        note = self._maybe_refresh(records)
        try:
            accounts = parse_accounts(json.dumps(records))
        except AmError as exc:
            return AgState((), (), now, str(exc))
        hosts = _hosts_for(self.app_active(), self.active(), self.running(), self.unified())
        return AgState(with_hosts(accounts, hosts), hosts, now, note)

    def _maybe_refresh(self, records: list[dict]) -> str | None:
        """When due, pull fresh quota for each account from Google. Cached quota is kept on failure."""
        if self._refreshed_at is not None and self.clock() - self._refreshed_at < self.refresh_every:
            return None
        self._refreshed_at = self.clock()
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
                record["quota"] = {**quota, "last_updated": int(time.time())}
                self.save_quota(email, quota)
        if failed:
            return "Could not refresh some Gemini quotas from Google; showing the last known numbers."
        return None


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


def _working_login(record: dict, email: str, refresh_token, candidates, adopt) -> tuple[dict, gemini_api.Renewed]:
    """The account's login to give Antigravity, renewed by Google: the first complete one, or else the
    first that Google renews. Antigravity can sign an account out to renew a login that is not complete."""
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
           apply_app=None, candidates=None, adopt=None) -> bool:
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
                                        adopt or gemini_store.adopt_token)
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
