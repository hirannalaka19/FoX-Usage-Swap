"""Switch Antigravity's account while Antigravity stays open.

Antigravity's windows and its command line share one login, so Antigravity follows a login that
another program changed: when its window gets the focus it compares the login in Windows
Credential Manager with the one it has, takes a changed one and reloads the window. FoX uses
just that. It writes the login (antigravity_login) and opens Antigravity again; the copy that
is already open then brings its own window to the front, and that focus starts the check.
Nothing is closed, and FoX sends nothing to Antigravity.

This was read in Antigravity 2.43. With an older or unknown version FoX asks to close
Antigravity first, as before.

Antigravity does not log that it took another login, but right after it asks Google about the
account again, and logs that. FoX looks for that line (it only reads the log) to tell you
whether Antigravity followed.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import gemini_store

FOLLOWS_SINCE = (2, 43)                          # the first version seen to follow a changed login
ACCOUNT_CHECK = b"v1internal:loadCodeAssist"     # in the log when Antigravity asks Google about its account
FOLLOW_TIMEOUT_S = 20.0                          # opening, reloading and asking takes a few seconds
POLL_S = 0.25


def version() -> tuple[int, int] | None:
    """The installed Antigravity's version (major, minor), from Antigravity.exe; None when unknown."""
    folder = gemini_store.antigravity_program_dir()
    exe = folder / "Antigravity.exe" if folder is not None else None
    if os.name != "nt" or exe is None or not exe.is_file():
        return None
    import ctypes
    import ctypes.wintypes as w
    api = ctypes.WinDLL("version")
    size = api.GetFileVersionInfoSizeW(str(exe), None)
    if not size:
        return None
    data, found, length = ctypes.create_string_buffer(size), ctypes.c_void_p(), w.UINT()
    if not (api.GetFileVersionInfoW(str(exe), 0, size, data)
            and api.VerQueryValueW(data, "\\", ctypes.byref(found), ctypes.byref(length))):
        return None
    fixed_info = ctypes.cast(found, ctypes.POINTER(w.DWORD * 4)).contents      # VS_FIXEDFILEINFO
    file_version = fixed_info[2]                                               # major << 16 | minor
    return file_version >> 16, file_version & 0xFFFF


def follows_login() -> bool:
    """The installed Antigravity takes a changed login while it is open."""
    found = version()
    return found is not None and found >= FOLLOWS_SINCE


@dataclass(frozen=True)
class LogMark:
    """How far Antigravity's log was: only what is added after it counts."""
    path: Path
    size: int


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def mark() -> LogMark:
    path = gemini_store.antigravity_app_dir() / "logs" / "language_server.log"
    return LogMark(path, _size(path))


def _added(since: LogMark) -> bytes:
    """What the log has gained; all of it when it was started anew (Antigravity restarted)."""
    start = since.size if _size(since.path) >= since.size else 0
    try:
        with since.path.open("rb") as handle:
            handle.seek(start)
            return handle.read()
    except OSError:
        return b""


def followed(since: LogMark, timeout: float = FOLLOW_TIMEOUT_S, clock: Callable[[], float] = time.monotonic,
             sleep: Callable[[float], None] = time.sleep) -> bool:
    """Wait until Antigravity asked Google about its account again. False when that was not seen in time."""
    deadline = clock() + timeout
    while ACCOUNT_CHECK not in _added(since):
        if clock() >= deadline:
            return False
        sleep(POLL_S)
    return True
