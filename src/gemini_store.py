"""Where Gemini accounts live on disk, without Antigravity Manager.

FoX keeps its own copy of each Gemini account (email, login tokens and the last
quota) under the app's data folder, one JSON file per account in the same shape
Antigravity Manager used. It is seeded once from any accounts the manager left
behind, and it also picks up whichever account Antigravity itself is signed in
with (`~/.gemini`), so signing into a new account inside Antigravity adds it
here. Switching writes the chosen account's login back to `~/.gemini` so
Antigravity uses it.

Token fields are kept only so switching and quota refresh work. They are never
logged, shown or copied anywhere else.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

TOKEN_KEYS = ("access_token", "refresh_token", "id_token", "token_type")
LOGIN_KEYS = (*TOKEN_KEYS, "scope")     # a login as FoX keeps it: its tokens and what it may do (its permissions)
APP_LOGIN_KEY = "agy.onboarding.lastLoginUsername"      # the Antigravity app's own sign-in, in app_storage.json
CREATE_NO_WINDOW = 0x08000000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
REPLACE_WAITS_S = (0.05, 0.1, 0.15, 0.2)  # before trying again to replace a file another program has open


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoX Usage Swap" / "gemini"


def accounts_dir() -> Path:
    return data_dir() / "accounts"


def gemini_dir() -> Path:
    return Path.home() / ".gemini"


def antigravity_app_dir() -> Path:
    """The Antigravity app's own settings folder (its sign-in is kept apart from ~/.gemini)."""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Antigravity"


def tools_accounts_dir() -> Path:
    return Path.home() / ".antigravity_tools" / "accounts"


def antigravity_installed() -> bool:
    """Antigravity itself is present (its data folder or program folder exists)."""
    local = os.environ.get("LOCALAPPDATA")
    return (gemini_dir() / "antigravity").exists() or (
        local is not None and (Path(local) / "Programs" / "antigravity").exists())


def antigravity_program_dir() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Programs" / "antigravity" if local else None


def _process_paths() -> list[str]:
    """Full paths of the running programs (Windows; those it may not look at are skipped)."""
    import ctypes
    import ctypes.wintypes as w
    psapi, kernel = ctypes.WinDLL("psapi"), ctypes.WinDLL("kernel32")
    ids = (w.DWORD * 4096)()
    used = w.DWORD()
    if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used)):
        raise OSError("EnumProcesses failed")
    paths = []
    for pid in ids[:used.value // ctypes.sizeof(w.DWORD)]:
        handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            continue
        try:
            buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                paths.append(buf.value)
        finally:
            kernel.CloseHandle(handle)
    return paths


def antigravity_running() -> bool:
    """Antigravity is open now: its window or its language server (which renews the login).
    Programs are matched by their folder, so another program's language_server.exe does not count."""
    if os.name != "nt":
        return False
    folder = antigravity_program_dir()
    try:
        if folder is not None:
            prefix = str(folder).lower() + os.sep
            return any(path.lower().startswith(prefix) for path in _process_paths())
    except OSError:
        pass
    try:
        out = subprocess.run(["tasklist", "/fi", "imagename eq Antigravity.exe", "/nh"],
                             capture_output=True, text=True, timeout=5, creationflags=CREATE_NO_WINDOW,
                             stdin=subprocess.DEVNULL)
        return "Antigravity.exe" in out.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def _read_json(path: Path) -> object | None:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _replace(tmp: Path, path: Path) -> None:
    """Put `tmp` in the place of `path`, waiting a moment while another program has that file open."""
    for wait in (*REPLACE_WAITS_S, None):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if wait is None:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(wait)


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, indent=2)
    _replace(tmp, path)


def _record_email(record: object) -> str | None:
    if isinstance(record, dict) and isinstance(record.get("email"), str) and "@" in record["email"]:
        return record["email"].strip().lower()
    return None


def _slug(email: str) -> str:
    return "".join(c if c.isalnum() or c in "@.-_" else "_" for c in email.lower())


def removed_path() -> Path:
    return data_dir() / "removed.json"


def removed_emails() -> set[str]:
    """Accounts the user removed: never copied back in from elsewhere until signed in again."""
    data = _read_json(removed_path())
    return {e.lower() for e in data if isinstance(e, str)} if isinstance(data, list) else set()


def _set_removed(emails: set[str]) -> None:
    _write_json(removed_path(), sorted(emails))


def _seed_from_tools(dest: Path) -> None:
    """Copy accounts Antigravity Manager left behind into our store, except ones the user removed."""
    source = tools_accounts_dir()
    if not source.is_dir():
        return
    removed = removed_emails()
    for path in source.glob("*.json"):
        record = _read_json(path)
        email = _record_email(record)
        if email is not None and email not in removed and not (dest / f"{_slug(email)}.json").exists():
            _write_json(dest / f"{_slug(email)}.json", record)


def set_app_email(email: str) -> None:
    """Tell the Antigravity app which account it signs in with (its last-login name), so it shows
    that account after a switch. Nothing is written when the app has no settings file."""
    path = antigravity_app_dir() / "app_storage.json"
    data = _read_json(path)
    if isinstance(data, dict):
        _write_json(path, {**data, APP_LOGIN_KEY: email.strip().lower()})


def app_email() -> str | None:
    """The account the Antigravity app is signed in with, from its own app_storage.json."""
    data = _read_json(antigravity_app_dir() / "app_storage.json")
    name = data.get(APP_LOGIN_KEY) if isinstance(data, dict) else None
    return name.strip().lower() if isinstance(name, str) and "@" in name else None


def unified_session() -> bool:
    """Antigravity shares the app's sign-in with its command line (its marker file is there).
    The ~/.gemini login is then a leftover that no Antigravity program uses."""
    return (gemini_dir() / "antigravity-unified-session").exists()


def active_email() -> str | None:
    """The account the Antigravity CLI is signed in with now, from ~/.gemini/google_accounts.json."""
    data = _read_json(gemini_dir() / "google_accounts.json")
    active = data.get("active") if isinstance(data, dict) else None
    return active.strip().lower() if isinstance(active, str) and "@" in active else None


def _active_login() -> dict | None:
    """The active account's email and tokens from ~/.gemini, to add it to our store."""
    email = active_email()
    creds = _read_json(gemini_dir() / "oauth_creds.json")
    if email is None or not isinstance(creds, dict) or not isinstance(creds.get("refresh_token"), str):
        return None
    token = {key: creds.get(key) for key in TOKEN_KEYS if isinstance(creds.get(key), str)}
    return {"id": email, "email": email, "name": email.split("@")[0], "token": token,
            "quota": {}, "disabled": False, "banned": False, "validation_blocked": False}


def _merge_active(dest: Path) -> None:
    """Add or update the account Antigravity is signed in with, keeping its stored quota."""
    login = _active_login()
    if login is None or login["email"] in removed_emails():
        return
    path = dest / f"{_slug(login['email'])}.json"
    existing = _read_json(path)
    if not isinstance(existing, dict):
        _write_json(path, login)
        return
    token = existing.get("token") if isinstance(existing.get("token"), dict) else {}
    if not _refresh_of(token):
        existing["token"] = {**token, **login["token"]}
        _write_json(path, existing)
        return
    # Never replace a stored login: the one in ~/.gemini may be refused by Google (it is the agy
    # CLI's), and overwriting a working login left the account's quota stuck. Keep it to try too.
    known = {_refresh_of(t) for t in (token, *_other_logins(existing))}
    if _refresh_of(login["token"]) not in known:
        existing["other_logins"] = [*_other_logins(existing), login["token"]]
        _write_json(path, existing)


def _refresh_of(token: object) -> str | None:
    value = token.get("refresh_token") if isinstance(token, dict) else None
    return value if isinstance(value, str) and value else None


def _other_logins(record: dict) -> list[dict]:
    others = record.get("other_logins")
    return [t for t in others if _refresh_of(t)] if isinstance(others, list) else []


def _manager_login(email: str) -> dict | None:
    """The login Antigravity Manager kept for this account, if its leftovers are still there."""
    source = tools_accounts_dir()
    if not source.is_dir():
        return None
    for path in source.glob("*.json"):
        record = _read_json(path)
        if _record_email(record) == email.lower():
            token = record.get("token")
            return token if _refresh_of(token) else None
    return None


def login_candidates(record: dict) -> list[dict]:
    """Every login known for an account, the stored one first: the ones to try when refreshing."""
    email = _record_email(record)
    stored = record.get("token") if isinstance(record, dict) else None
    found = [stored, *(_other_logins(record) if isinstance(record, dict) else []),
             _manager_login(email) if email else None]
    out: list[dict] = []
    for token in found:
        if _refresh_of(token) and _refresh_of(token) not in {_refresh_of(t) for t in out}:
            out.append(token)
    return out


def write_private(path: Path, text: str) -> None:
    """A file only this Windows user can read (it lives under their own AppData)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def remember_login(email: str, token: dict) -> None:
    """Keep a login Antigravity used, so FoX can switch back to that account. A new account is
    added; a known one keeps it as another login to try. A removed account is not brought back."""
    email = email.strip().lower()
    token = {key: value for key, value in token.items() if key in TOKEN_KEYS and isinstance(value, str)}
    if not _refresh_of(token) or email in removed_emails():
        return
    record = record_for(email)
    if not isinstance(record, dict):
        add_login(email, token, {})
        return
    if _refresh_of(token) in {_refresh_of(t) for t in login_candidates(record)}:
        return
    record["other_logins"] = [*_other_logins(record), token]
    _write_json(accounts_dir() / f"{_slug(email)}.json", record)


def note_scope(email: str, refresh_token: str, scope: str) -> None:
    """Remember what a login may do: the permissions Google named when it renewed that login. They
    tell whether Antigravity will take the login as it is (see antigravity_data.needs_sign_in)."""
    record = record_for(email)
    if not isinstance(record, dict) or not scope:
        return
    stored = record.get("token") if isinstance(record.get("token"), dict) else None
    changed = False
    for login in (stored, *_other_logins(record)):
        if login is not None and _refresh_of(login) == refresh_token and login.get("scope") != scope:
            login["scope"] = scope
            changed = True
    if changed:
        _write_json(accounts_dir() / f"{_slug(email)}.json", record)


def adopt_token(email: str, token: dict) -> None:
    """Make a login that Google accepted the account's stored one; the old one is kept as another.
    Each login keeps its own permissions; other details of the account (its project) stay."""
    record = record_for(email)
    if not isinstance(record, dict) or not _refresh_of(token):
        return
    old = record.get("token") if isinstance(record.get("token"), dict) else {}
    keep = {key: value for key, value in old.items() if key not in LOGIN_KEYS}
    record["token"] = {**keep, **token}
    others = [t for t in _other_logins(record) if _refresh_of(t) != _refresh_of(token)]
    if _refresh_of(old) and _refresh_of(old) != _refresh_of(token):
        others.append({key: value for key, value in old.items() if key in LOGIN_KEYS})
    record["other_logins"] = others
    _write_json(accounts_dir() / f"{_slug(email)}.json", record)


def load_records() -> list[dict]:
    """Every known Gemini account as a raw record (same shape parse_account reads)."""
    dest = accounts_dir()
    dest.mkdir(parents=True, exist_ok=True)
    _seed_from_tools(dest)
    _merge_active(dest)
    records: dict[str, dict] = {}
    for path in sorted(dest.glob("*.json")):
        record = _read_json(path)
        email = _record_email(record)
        if email is not None:
            records[email] = record
    return list(records.values())


def record_for(email: str) -> dict | None:
    return _read_json(accounts_dir() / f"{_slug(email)}.json")


def save_quota(email: str, quota: dict) -> None:
    """Store fresh quota on an account, keeping its tokens."""
    record = record_for(email)
    if isinstance(record, dict):
        record["quota"] = {**quota, "last_updated": int(time.time())}
        _write_json(accounts_dir() / f"{_slug(email)}.json", record)


def add_login(email: str, token: dict, quota: dict) -> None:
    """Store an account signed in from FoX's browser sign-in. A login the user just made becomes the
    stored one; an older one is kept to try as well."""
    email = email.strip().lower()
    path = accounts_dir() / f"{_slug(email)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    removed = removed_emails()
    if email in removed:                     # signing in again is how a removed account comes back
        _set_removed(removed - {email})
    record = _read_json(path)
    if not isinstance(record, dict):
        record = {"id": email, "email": email, "name": email.split("@")[0], "disabled": False,
                  "banned": False, "validation_blocked": False}
    old = record.get("token") if isinstance(record.get("token"), dict) else {}
    others = [t for t in _other_logins(record) if _refresh_of(t) != _refresh_of(token)]
    if _refresh_of(old) and _refresh_of(old) != _refresh_of(token):
        others.append({key: value for key, value in old.items() if key in LOGIN_KEYS})
    record["token"] = token
    record["other_logins"] = others
    had = record.get("quota") if isinstance(record.get("quota"), dict) else {}
    if quota or not had:                     # no limits read this time: the ones it had stay
        kept = {"models": had["models"]} if "models" in had and "models" not in quota else {}
        record["quota"] = {**kept, **quota, "last_updated": int(time.time())}
    _write_json(path, record)


def delete_record(email: str) -> None:
    """Forget an account. Does not sign Antigravity out; it only drops our copy, and remembers the
    removal so the account is not copied back in from the manager's leftovers or ~/.gemini."""
    _set_removed(removed_emails() | {email.strip().lower()})
    (accounts_dir() / f"{_slug(email)}.json").unlink(missing_ok=True)


def apply_switch(email: str, access_token: str, expiry_ts: int) -> None:
    """Write the account's login into ~/.gemini so Antigravity uses it."""
    record = record_for(email)
    token = record.get("token") if isinstance(record, dict) else None
    if not isinstance(token, dict) or not isinstance(token.get("refresh_token"), str):
        raise GeminiStoreError("This account has no saved login. Sign into it once inside Antigravity.")
    creds = {
        "access_token": access_token,
        "refresh_token": token["refresh_token"],
        "token_type": token.get("token_type", "Bearer"),
        "id_token": token.get("id_token", ""),
        "expiry_date": expiry_ts * 1000,
        "scope": "https://www.googleapis.com/auth/cloud-platform",
    }
    _write_json(gemini_dir() / "oauth_creds.json", creds)
    accounts = _read_json(gemini_dir() / "google_accounts.json")
    accounts = accounts if isinstance(accounts, dict) else {"old": []}
    accounts["active"] = email
    _write_json(gemini_dir() / "google_accounts.json", accounts)


class GeminiStoreError(Exception):
    """A Gemini account could not be read or switched on disk."""
