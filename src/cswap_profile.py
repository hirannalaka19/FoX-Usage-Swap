"""Account profile (plan, role, organization, ...) and cswap's own settings.

cswap's `list --json` has neither, so they are read straight from files:

* Profile: the `oauthAccount` object Claude Code saves. cswap keeps a copy per
  account in its backup folder; the active account's live copy is in
  ~/.claude.json. Only `oauthAccount` is read, never tokens.
* cswap settings: sequence.json (priority / threshold / disabled per slot),
  mappings.json (folders mapped with `cswap map`) and settings.json (global
  auto-switch threshold).
* Whether open chats carry on after a switch: one entry of the `env` block in
  Claude Code's settings.json. Nothing else of that file is looked at.

Everything here is read-only.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from cswap_data import Account, CswapSettings, Profile, Snapshot, parse_time

DEFAULT_THRESHOLD = 90.0
# Claude Code's own switch: with it, an open chat carries on after the account changed instead of
# stopping to ask which account to use.
ACCOUNT_DIALOG_FLAG = "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG"
TRUE_WORDS = ("1", "true", "yes", "on")
_cache: dict[Path, tuple[float, object]] = {}


# ---------- plan / profile ----------

def profile_from_oauth(oauth: object) -> Profile | None:
    if not isinstance(oauth, dict):
        return None
    role = oauth.get("organizationRole") or oauth.get("workspaceRole")
    extra = oauth.get("hasExtraUsageEnabled")
    return Profile(
        role=str(role) if role else None,
        organization=str(oauth.get("organizationName") or "") or None,
        subscribed_since=parse_time(oauth.get("subscriptionCreatedAt")),
        extra_usage_enabled=extra if isinstance(extra, bool) else None,
    )


def backup_root(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".claude-swap-backup"


def live_config_path(home: Path | None = None) -> Path:
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    if override:
        return Path(override) / ".claude.json"
    return (home or Path.home()) / ".claude.json"


def _read_json(path: Path) -> object:
    """Parsed JSON, cached by modification time; None if missing or broken."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    cached = _cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    _cache[path] = (mtime, data)
    return data


def claude_settings_path(home: Path | None = None) -> Path:
    """Claude Code's own settings file."""
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(override) if override else (home or Path.home()) / ".claude") / "settings.json"


def _is_on(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower() in TRUE_WORDS


def chats_carry_on(home: Path | None = None) -> bool:
    """After a switch, open Claude Code chats go on with the new account without asking: Claude
    Code's switch for that is on, in its settings file or in the environment."""
    if _is_on(os.environ.get(ACCOUNT_DIALOG_FLAG)):
        return True
    data = _read_json(claude_settings_path(home))
    env = data.get("env") if isinstance(data, dict) else None
    return isinstance(env, dict) and _is_on(env.get(ACCOUNT_DIALOG_FLAG))


def read_oauth_account(path: Path) -> dict | None:
    data = _read_json(path)
    oauth = data.get("oauthAccount") if isinstance(data, dict) else None
    return oauth if isinstance(oauth, dict) else None


def profile_for_account(account: Account, home: Path | None = None) -> Profile | None:
    candidates: list[Path] = []
    if account.active:
        candidates.append(live_config_path(home))
    configs = backup_root(home) / "configs"
    candidates.append(configs / f".claude-config-{account.number}-{account.email}.json")
    for path in candidates:
        oauth = read_oauth_account(path)
        email = str(oauth.get("emailAddress") or "").lower() if oauth else ""
        if oauth and (not email or email == account.email.lower()):
            return profile_from_oauth(oauth)
    return None


# ---------- cswap settings ----------

def global_threshold(root: Path) -> float:
    data = _read_json(root / "settings.json")
    section = data.get("autoswitch") if isinstance(data, dict) else None
    value = section.get("threshold") if isinstance(section, dict) else None
    return float(value) if _is_number(value) else DEFAULT_THRESHOLD


def folders_by_email(root: Path) -> dict[str, tuple[str, ...]]:
    data = _read_json(root / "mappings.json")
    mappings = data.get("mappings") if isinstance(data, dict) else None
    out: dict[str, list[str]] = {}
    if isinstance(mappings, dict):
        for folder, entry in mappings.items():
            email = entry.get("email") if isinstance(entry, dict) else None
            if isinstance(email, str):
                out.setdefault(email.lower(), []).append(str(folder))
    return {k: tuple(sorted(v)) for k, v in out.items()}


def settings_for_account(account: Account, root: Path, default_threshold: float,
                         folders: dict[str, tuple[str, ...]]) -> CswapSettings:
    data = _read_json(root / "sequence.json")
    accounts = data.get("accounts") if isinstance(data, dict) else None
    record = accounts.get(str(account.number)) if isinstance(accounts, dict) else None
    record = record if isinstance(record, dict) else {}
    priority = record.get("priority")
    # Paused and the per-account threshold are part of cswap's JSON (documented);
    # priority is not, so it still comes from cswap's own file.
    threshold = account.cswap_threshold
    if threshold is None and _is_number(record.get("threshold")):
        threshold = float(record["threshold"])        # older cswap without the JSON field
    return CswapSettings(
        priority=int(priority) if _is_number(priority) else 0,
        threshold=threshold if threshold is not None else default_threshold,
        threshold_overridden=threshold is not None,
        disabled=account.cswap_disabled or record.get("disabled") is True,
        folders=folders.get(account.email.lower(), ()),
    )


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def format_notices(snapshot: Snapshot, root: Path) -> tuple[str, ...]:
    """Warn when cswap's own files no longer look the way this app reads them."""
    if not snapshot.accounts or not root.exists():
        return ()
    notices: list[str] = []
    sequence = _read_json(root / "sequence.json")
    slots = sequence.get("accounts") if isinstance(sequence, dict) else None
    if not isinstance(slots, dict) or not any(str(a.number) in slots for a in snapshot.accounts):
        notices.append("The account settings file has a new layout. Priority, threshold and pause may be wrong.")
    configs = root / "configs"
    saved = [configs / f".claude-config-{a.number}-{a.email}.json" for a in snapshot.accounts]
    present = [p for p in saved if p.exists()]
    if present and not any(read_oauth_account(p) for p in present):
        notices.append("The saved profiles have a new layout. Role and organization may be missing.")
    return tuple(notices)


def enrich(snapshot: Snapshot, home: Path | None = None) -> Snapshot:
    """Attach profile and cswap settings to every account."""
    root = backup_root(home)
    default = global_threshold(root)
    folders = folders_by_email(root)
    accounts = tuple(
        replace(a, profile=profile_for_account(a, home),
                settings=settings_for_account(a, root, default, folders))
        for a in snapshot.accounts
    )
    notices = (*snapshot.notices, *format_notices(snapshot, root))
    return replace(snapshot, accounts=accounts, notices=notices)
