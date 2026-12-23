"""Keep a text readable only by this Windows account, with Windows' own data protection (DPAPI).

`seal` gives back a text that only this Windows user can open again on this PC, and `unseal`
opens it. The key is Windows' own, tied to the user's Windows sign-in: the app keeps no password
or key of its own. A copy of a sealed file is of no use on another PC or to another Windows
account. A program that runs as this user can still ask Windows to open it, as the app does.

Where Windows' protection is not there (another system) `seal` gives None and the caller keeps
the text as it is. `unseal` gives None for anything it cannot open.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import os
from functools import lru_cache

CRYPTPROTECT_UI_FORBIDDEN = 0x1          # never show a window: fail instead
PROTECT, UNPROTECT = "CryptProtectData", "CryptUnprotectData"


class _Blob(ctypes.Structure):
    """Windows' DATA_BLOB: a length and a pointer to that many bytes."""
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


@lru_cache(maxsize=1)
def _windows():
    """(crypt32, LocalFree) with their argument types set; None where they do not exist."""
    if os.name != "nt":
        return None
    try:
        crypt32, kernel32 = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    except OSError:
        return None
    for name in (PROTECT, UNPROTECT):
        function = getattr(crypt32, name)
        function.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p,
                             ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Blob)]
        function.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32.LocalFree


def _run(name: str, data: bytes) -> bytes | None:
    """`data` through CryptProtectData or CryptUnprotectData; None when Windows refuses."""
    windows = _windows()
    if windows is None or not data:
        return None
    crypt32, local_free = windows
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    done = getattr(crypt32, name)(ctypes.byref(source), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN,
                                  ctypes.byref(result))
    if not done:
        return None
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        local_free(ctypes.cast(result.data, ctypes.c_void_p))


def seal(text: str) -> str | None:
    """`text` as only this Windows account can read it back; None where Windows cannot do that."""
    sealed = _run(PROTECT, text.encode("utf-8"))
    return base64.b64encode(sealed).decode("ascii") if sealed else None


def unseal(sealed: str) -> str | None:
    """The text `seal` was given. None when it cannot be opened: it was sealed for another Windows
    account or on another PC, the Windows password was reset, or the value is damaged."""
    try:
        opened = _run(UNPROTECT, base64.b64decode(sealed, validate=True))
        return opened.decode("utf-8") if opened is not None else None
    except (binascii.Error, ValueError, TypeError, UnicodeDecodeError):
        return None
