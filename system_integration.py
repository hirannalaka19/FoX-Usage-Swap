"""Windows integration: start with Windows, single instance, global hotkeys, taskbar progress."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import queue
import subprocess
import threading
from pathlib import Path

from resources import launch_command

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "FoXUsageSwap"
START_HIDDEN_FLAG = "--tray"
MUTEX_NAME = "Local\\FoXUsageSwap.SingleInstance"
ERROR_ALREADY_EXISTS = 183
MAX_REQUEST_LEN = 200

MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
# id -> (virtual key, command put on the queue, label)
HOTKEYS = {
    0xF0C5: (0x46, ("toggle",), "Ctrl+Alt+F"),      # F: show or hide the window
    0xF0C6: (0x42, ("best",), "Ctrl+Alt+B"),        # B: switch to the best next account
}
HOTKEY_TEXT = "Ctrl+Alt+F"
HOTKEY_BEST_TEXT = "Ctrl+Alt+B"


# ---------- start with Windows ----------

def autostart_command() -> str:
    return subprocess.list2cmdline([*launch_command(), START_HIDDEN_FLAG])


def autostart_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, RUN_VALUE)
            return bool(value)
    except (OSError, ImportError):
        return False


def set_autostart(enabled: bool) -> bool:
    """Add or remove the per-user Run entry. Returns True when the change stuck."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
    except (OSError, ImportError):
        return False
    return autostart_enabled() == enabled


# ---------- single instance ----------

def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXUsageSwap"


class SingleInstance:
    """First copy holds a named mutex; later copies leave it a request and exit.

    A request is one line of text: "show", or a `foxusageswap://...` link from a
    notification button.
    """

    def __init__(self, name: str = MUTEX_NAME, folder: Path | None = None) -> None:
        self.name = name
        self.request_file = (folder or app_data_dir()) / "show.request"
        self._handle = None

    def acquire(self) -> bool:
        """True when this is the only running copy."""
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.restype = wt.HANDLE
            kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
            ctypes.set_last_error(0)
            self._handle = kernel32.CreateMutexW(None, False, self.name)
            return ctypes.get_last_error() != ERROR_ALREADY_EXISTS
        except (AttributeError, OSError):
            return True  # cannot tell: let the app run

    def release(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except (AttributeError, OSError):
                pass
            self._handle = None

    def send(self, request: str = "show") -> None:
        try:
            self.request_file.parent.mkdir(parents=True, exist_ok=True)
            self.request_file.write_text(request[:MAX_REQUEST_LEN], encoding="utf-8")
        except OSError:
            pass

    def consume(self) -> str | None:
        """The pending request (once), or None."""
        try:
            text = self.request_file.read_text(encoding="utf-8").strip()[:MAX_REQUEST_LEN]
            self.request_file.unlink()
        except OSError:
            return None
        return text or "show"


# ---------- global hotkeys ----------

class HotkeyListener:
    """Registers the app's system-wide hotkeys; each press puts its command on the queue."""

    def __init__(self, commands: queue.Queue) -> None:
        self.commands = commands
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self.registered: tuple[str, ...] = ()      # labels of the hotkeys that were taken

    def start(self) -> bool:
        """True when at least the show/hide hotkey was registered."""
        if self._thread is not None:
            return bool(self.registered)
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2)
        if not self.registered:
            self._thread = None
        return HOTKEY_TEXT in self.registered

    def _run(self) -> None:
        taken: list[int] = []
        try:
            user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
            self._thread_id = kernel32.GetCurrentThreadId()
            for hotkey_id, (vk, _command, _label) in HOTKEYS.items():
                if user32.RegisterHotKey(None, hotkey_id, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, vk):
                    taken.append(hotkey_id)
        except (AttributeError, OSError):
            taken = []
        self.registered = tuple(HOTKEYS[i][2] for i in taken)
        self._ready.set()
        if not taken:
            return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in HOTKEYS:
                self.commands.put(HOTKEYS[msg.wParam][1])
        for hotkey_id in taken:
            user32.UnregisterHotKey(None, hotkey_id)
        self.registered = ()

    def stop(self) -> None:
        thread, self._thread = self._thread, None
        if thread is None or not self._thread_id:
            return
        try:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        except (AttributeError, OSError):
            pass
        thread.join(timeout=2)


# ---------- taskbar progress bar ----------

class _Guid(ctypes.Structure):
    _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text: str) -> _Guid:
        parts = text.strip("{}").split("-")
        tail = bytes.fromhex(parts[3] + parts[4])
        return cls(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), (ctypes.c_ubyte * 8)(*tail))


CLSID_TASKBAR_LIST = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
IID_TASKBAR_LIST3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"
TASKBAR_STATES = {"none": 0, "ok": 2, "bad": 4, "warn": 8}     # TBPF_* flags
_VT_HRINIT, _VT_SET_VALUE, _VT_SET_STATE = 3, 9, 10            # ITaskbarList3 vtable slots


class TaskbarProgress:
    """Usage shown as the progress bar on the app's taskbar button (green / amber / red)."""

    def __init__(self) -> None:
        self._ptr = None
        self._last: tuple | None = None
        try:
            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)
            ptr = ctypes.c_void_p()
            clsid, iid = _Guid.parse(CLSID_TASKBAR_LIST), _Guid.parse(IID_TASKBAR_LIST3)
            if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr)) == 0 and ptr:
                self._ptr = ptr
                self._call(_VT_HRINIT, ctypes.c_long)
        except (AttributeError, OSError):
            self._ptr = None

    @property
    def available(self) -> bool:
        return self._ptr is not None

    def _call(self, slot: int, restype, *argtypes_and_args):
        vtable = ctypes.cast(self._ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        argtypes = [a for a, _v in argtypes_and_args]
        values = [v for _a, v in argtypes_and_args]
        func = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[slot])
        return func(self._ptr, *values)

    def reset(self) -> None:
        """Forget what was last shown: Windows drops the bar when the taskbar button is recreated."""
        self._last = None

    def show(self, hwnd: int, pct: float | None, status: str) -> None:
        """Set the bar to pct (0-100) with a state colour; None or "none" clears it."""
        if self._ptr is None or not hwnd:
            return
        state = TASKBAR_STATES.get(status, 0) if pct is not None else 0
        key = (hwnd, None if pct is None else round(pct), state)
        if key == self._last:
            return
        self._last = key
        try:
            self._call(_VT_SET_STATE, ctypes.c_long, (wt.HWND, hwnd), (ctypes.c_int, state))
            if state:
                value = max(1, min(100, round(pct)))
                self._call(_VT_SET_VALUE, ctypes.c_long, (wt.HWND, hwnd),
                           (ctypes.c_ulonglong, value), (ctypes.c_ulonglong, 100))
        except (OSError, ValueError):
            self._ptr = None


def top_level_hwnd(widget) -> int:
    """The real window handle of a Tk top-level (Tk's own id is a child of it)."""
    try:
        return ctypes.windll.user32.GetParent(widget.winfo_id()) or 0
    except (AttributeError, OSError):
        return 0
