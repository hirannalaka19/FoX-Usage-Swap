"""Account profile (plan, role, organization, ...) and cswap's own settings.

cswap's `list --json` has neither, so they are read straight from files:

* Profile: the `oauthAccount` object Claude Code saves. cswap keeps a copy per
  account in its backup folder; the active account's live copy is in
  ~/.claude.json. Only `oauthAccount` is read, never tokens.
* cswap settings: sequence.json (priority / threshold / disabled per slot),
  mappings.json (folders mapped with `cswap map`) and settings.json (global
  auto-switch threshold).

Everything here is read-only.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from cswap_data import Account, CswapSettings, Plan, Profile, Snapshot, parse_time

DEFAULT_THRESHOLD = 90.0
_cache: dict[Path, tuple[float, object]] = {}


# ---------- plan / profile ----------

def plan_from_oauth(oauth: object) -> Plan | None:
    """Map a Claude Code `oauthAccount` profile to a display plan."""
    if not isinstance(oauth, dict):
        return None
    org_type = str(oauth.get("organizationType") or "").lower()
    tiers = " ".join(
        str(oauth.get(k) or "").lower()
        for k in ("userRateLimitTier", "organizationRateLimitTier", "rateLimitTier")
    )
    seat = str(oauth.get("seatTier") or "").lower()
    if not org_type:
        return None
    if "max" in org_type:
        if "20x" in tiers:
            return Plan("Max 20x", "max")
        if "5x" in tiers:
            return Plan("Max 5x", "max")
        return Plan("Max", "max")
    if "pro" in org_type:
        return Plan("Pro", "pro")
    if "team" in org_type:
        if "premium" in seat:
            return Plan("Team Premium", "team")
        if "standard" in seat:
            return Plan("Team Standard", "team")
        return Plan("Team", "team")
    if "enterprise" in org_type:
        return Plan("Enterprise", "enterprise")
    if "free" in org_type:
        return Plan("Free", "free")
    label = org_type.removeprefix("claude_").replace("_", " ").strip().title()
    return Plan(label, "other") if label else None


def profile_from_oauth(oauth: object) -> Profile | None:
    if not isinstance(oauth, dict):
        return None
    role = oauth.get("organizationRole") or oauth.get("workspaceRole")
    extra = oauth.get("hasExtraUsageEnabled")
    return Profile(
        plan=plan_from_oauth(oauth),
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
    threshold = record.get("threshold")
    priority = record.get("priority")
    return CswapSettings(
        priority=int(priority) if _is_number(priority) else 0,
        threshold=float(threshold) if _is_number(threshold) else default_threshold,
        threshold_overridden=_is_number(threshold),
        disabled=bool(record.get("disabled")),
        folders=folders.get(account.email.lower(), ()),
    )


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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
    return replace(snapshot, accounts=accounts)
