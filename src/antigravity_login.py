"""Switch the Antigravity app's account by rewriting Antigravity's own login.

Antigravity 2.x keeps the Google login its app and command line share (its "unified
session") in Windows Credential Manager, entry `gemini:antigravity-unified`: UTF-8 JSON
with the tokens, `auth_method: consumer`, `unified: true`, the account's email and a
`writer_id`. An open Antigravity follows a changed login from version 2.43 (see
antigravity_live); an older one may write its own back, so there the caller makes sure
Antigravity is closed first. FoX keeps a copy of the login it replaces (in its own folder,
sealed for this Windows account, and as a login of that account so it can switch back),
reads the entry back to check the write, and puts the old login back if the check fails.
Tokens are never logged or shown.
"""

from __future__ import annotations

import ctypes
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import error_log
import gemini_store

TARGET = "gemini:antigravity-unified"
USER = "antigravity-unified"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
WRITER_ID_BYTES = 32                  # Antigravity's writer ids are 43 url-safe characters


class AppLoginError(Exception):
    """A switch of the Antigravity app's login that did not happen; the message is safe to show."""


@dataclass(frozen=True)
class Store:
    """Where Antigravity's login lives: read(target) -> blob or None; write(target, user, blob)."""
    read: Callable[[str], bytes | None]
    write: Callable[[str, str, bytes], None]


def windows_store() -> Store:
    """Windows Credential Manager, through advapi32 (generic credentials)."""
    import ctypes.wintypes as w

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR),
                    ("LastWritten", w.FILETIME), ("CredentialBlobSize", w.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", w.DWORD),
                    ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR),
                    ("UserName", w.LPWSTR)]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)

    def read(target: str) -> bytes | None:
        found = ctypes.POINTER(CREDENTIAL)()
        if not advapi.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(found)):
            return None
        try:
            cred = found.contents
            return bytes(cred.CredentialBlob[:cred.CredentialBlobSize])
        finally:
            advapi.CredFree(found)

    def write(target: str, user: str, blob: bytes) -> None:
        data = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = CREDENTIAL(Flags=0, Type=CRED_TYPE_GENERIC, TargetName=target, Comment=None,
                          CredentialBlobSize=len(blob), CredentialBlob=ctypes.cast(data, ctypes.POINTER(ctypes.c_ubyte)),
                          Persist=CRED_PERSIST_LOCAL_MACHINE, AttributeCount=0, Attributes=None,
                          TargetAlias=None, UserName=user)
        if not advapi.CredWriteW(ctypes.byref(cred), 0):
            raise OSError(ctypes.get_last_error(), "Windows would not save Antigravity's login")

    return Store(read, write)


def backup_path() -> Path:
    return gemini_store.login_backup_path()


def parse(blob: bytes | None) -> dict | None:
    """Antigravity's login as a dict, when it has an email and a refresh token."""
    try:
        doc = json.loads(blob.decode("utf-8")) if blob else None
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("token"), dict):
        return None
    email, refresh = doc.get("id_token_email"), doc["token"].get("refresh_token")
    if not (isinstance(email, str) and "@" in email and isinstance(refresh, str) and refresh):
        return None
    return doc


def build(email: str, access: str, refresh: str, expires_in: int, now: datetime) -> dict:
    """A login in the shape Antigravity writes it."""
    expiry = (now + timedelta(seconds=expires_in)).astimezone(timezone.utc)
    return {
        "token": {"access_token": access, "token_type": "Bearer", "refresh_token": refresh,
                  "expiry": expiry.isoformat(timespec="microseconds").replace("+00:00", "Z")},
        "auth_method": "consumer",
        "unified": True,
        "id_token_email": email,
        "writer_id": secrets.token_urlsafe(WRITER_ID_BYTES),
    }


def current_email(store: Store | None = None) -> str | None:
    """The account Antigravity's login is for now."""
    doc = parse((store or windows_store()).read(TARGET))
    return doc["id_token_email"].strip().lower() if doc else None


def _keep_old(blob: bytes, doc: dict | None) -> None:
    """A copy of the login being replaced, and that login kept on its account to switch back to."""
    gemini_store.write_sealed(backup_path(), blob.decode("utf-8", errors="replace"))
    if doc is not None:
        gemini_store.remember_login(doc["id_token_email"], doc["token"])


def switch_app(email: str, access: str, refresh: str, expires_in: int, *,
               store: Store | None = None, now: datetime | None = None) -> None:
    """Make Antigravity's login the given account's. Raises AppLoginError. Antigravity must be closed,
    unless it follows a changed login (antigravity_live)."""
    store = store or windows_store()
    email = email.strip().lower()
    old_blob = store.read(TARGET)
    old = parse(old_blob)
    if old_blob and (old is None or old["token"]["refresh_token"] != refresh):     # not the same login again
        _keep_old(old_blob, old)
    doc = build(email, access, refresh, expires_in, now or datetime.now(timezone.utc))
    try:
        store.write(TARGET, USER, json.dumps(doc, separators=(",", ":")).encode("utf-8"))
    except OSError:
        raise AppLoginError("Windows would not save Antigravity's login; it was left as it was.") from None
    check = parse(store.read(TARGET))
    if check is None or check["id_token_email"] != email or check["token"]["refresh_token"] != refresh:
        if old_blob:
            store.write(TARGET, USER, old_blob)
        raise AppLoginError("Antigravity's login did not change; it was left as it was.")
    try:
        gemini_store.set_app_email(email)
    except OSError as exc:             # the login is changed; Antigravity notes the account itself later
        error_log.write(f"Could not note the new account in Antigravity's app_storage.json: {exc.strerror}")
