"""Take the README screenshots from the demo accounts (no real account is read or shown).

    python scripts/make_screenshots.py            writes docs/img/*.png
    python scripts/make_screenshots.py OUT_DIR    writes them somewhere else

Each picture is one run of the app with made-up data (see scripts/demo.py),
captured with Windows' PrintWindow, so it works even when other windows are
in front. Windows only.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import tempfile
import time
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from PIL import Image  # noqa: E402

import demo  # noqa: E402
import ui_theme as t  # noqa: E402
from app_window import FoxUsageSwapApp  # noqa: E402

DEFAULT_OUT = ROOT / "docs" / "img"
SETTLE_S = 1.2
PW_RENDERFULLCONTENT = 2
SETTINGS_AUTO, SETTINGS_UPDATES = 3, 5

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32


class BitmapInfo(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("rest", ctypes.c_uint32 * 5), ("pad", ctypes.c_uint32)]


@dataclass(frozen=True)
class Shot:
    name: str
    theme: str = "dark"
    view: str = "focus"
    settings: dict = field(default_factory=dict)
    window: Callable[[FoxUsageSwapApp], tk.Misc] | None = None      # None: the main window


def _strip(app: FoxUsageSwapApp) -> tk.Misc:
    app.root.withdraw()                  # the strip only shows while the window is away
    app._set_strip("top")
    return app.strip


def _bubble(app: FoxUsageSwapApp) -> tk.Misc:
    app._set_bubble(True)
    return app.bubble


def _folded(app: FoxUsageSwapApp) -> tk.Misc:
    """Just the "In use now" card, as the window opens (the list comes with a click)."""
    if not app.list_folded:
        app._fold_list()
    return app.root


def _settings(section: int) -> Callable[[FoxUsageSwapApp], tk.Misc]:
    def opened(app: FoxUsageSwapApp) -> tk.Misc:
        app.open_settings(section=section)
        return app.settings_dialog
    return opened


SHOTS = (
    Shot("main"),
    Shot("in-use", settings={"fold_list": True}, window=_folded),
    Shot("main-light", theme="light"),
    Shot("all-accounts", view="all"),
    Shot("compact", view="all", settings={"compact": True}),
    Shot("details", settings={"expanded": ["studio@example.com"]}),
    Shot("antigravity", view="all", settings={"provider": "gemini", "expanded": ["ag:design@example.com"]}),
    Shot("taskbar-strip", window=_strip),
    Shot("settings-auto-switch", window=_settings(SETTINGS_AUTO)),
    Shot("settings-updates", window=_settings(SETTINGS_UPDATES)),
    Shot("bubble", window=_bubble),
)


def grab(widget: tk.Misc, path: Path) -> None:
    """Save a picture of the widget's top-level window."""
    hwnd = user32.GetParent(widget.winfo_id()) or widget.winfo_id()
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    window_dc = user32.GetWindowDC(hwnd)
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    gdi32.SelectObject(memory_dc, bitmap)
    user32.PrintWindow(hwnd, memory_dc, PW_RENDERFULLCONTENT)
    info = BitmapInfo()
    info.biSize, info.biWidth, info.biHeight, info.biPlanes, info.biBitCount = 40, width, -height, 1, 32
    pixels = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memory_dc, bitmap, 0, height, pixels, ctypes.byref(info), 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory_dc)
    user32.ReleaseDC(hwnd, window_dc)
    Image.frombuffer("RGBA", (width, height), pixels, "raw", "BGRA", 0, 1).convert("RGB").save(path, optimize=True)


def pump(root: tk.Misc, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def take(shot: Shot, out: Path) -> list[str]:
    """Run the demo once for this picture. Returns the errors Tk reported, if any."""
    root = tk.Tk()
    root.withdraw()
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="fox-shot-") as folder:
        services = demo.demo_services(Path(folder), theme=shot.theme, view=shot.view,
                                      alerts_enabled=False, **{"fold_list": False, **shot.settings})
        app = FoxUsageSwapApp(root, services)
        root.report_callback_exception = lambda kind, value, _trace: errors.append(f"{kind.__name__}: {value}")
        root.update_idletasks()
        t.style_titlebar(root)
        root.deiconify()
        pump(root, SETTLE_S)
        target = shot.window(app) if shot.window else root
        pump(root, SETTLE_S)
        grab(target, out / f"{shot.name}.png")
        app.quit()
    t.set_theme("dark")
    return errors


def main(argv: list[str]) -> int:
    out = Path(argv[0]).resolve() if argv else DEFAULT_OUT
    out.mkdir(parents=True, exist_ok=True)
    t.enable_dpi_awareness()
    failed = False
    for shot in SHOTS:
        errors = take(shot, out)
        failed = failed or bool(errors)
        sys.stdout.write(f"{shot.name}.png" + ("".join(f"\n  error: {e}" for e in errors)) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
