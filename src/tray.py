"""System tray icon (pystray). Runs on its own thread.

Tray callbacks never touch Tk directly: they push a command onto a queue that
the Tk main loop drains, because Tk is not thread-safe.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    import pystray
except ImportError:  # app still works without a tray
    pystray = None

ICON_SIZE = 64
TOOLTIP_MAX = 120
STATUS_COLORS = {"ok": (52, 211, 153), "warn": (251, 191, 36), "bad": (248, 113, 113), "idle": (100, 107, 125)}
NUMBER_BG = (10, 11, 13, 255)
NUMBER_FONTS = ("segoeuib.ttf", "seguisb.ttf", "arialbd.ttf")


@dataclass(frozen=True)
class TrayAccount:
    number: int
    label: str
    active: bool


@dataclass(frozen=True)
class TrayState:
    tooltip: str = "FoX Usage Swap"
    status: str = "idle"           # ok | warn | bad | idle
    accounts: tuple[TrayAccount, ...] = ()
    pinned: bool = False
    auto: bool = False             # auto-switch on
    best: str | None = None        # name of the best account to switch to
    number: str | None = None      # usage figure drawn on the icon, e.g. "61"
    bubble: bool = False           # floating bubble shown

TRAY_STOP_WAIT_S = 1.0      # how long quitting waits for the tray icon to go


def tray_available() -> bool:
    return pystray is not None


def _number_font(size: int) -> ImageFont.ImageFont:
    for name in NUMBER_FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def number_icon(text: str, status: str) -> Image.Image:
    """The usage figure itself as the icon: dark tile, number in the status colour."""
    img = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    color = STATUS_COLORS.get(status, STATUS_COLORS["idle"]) + (255,)
    draw.rounded_rectangle((1, 1, ICON_SIZE - 2, ICON_SIZE - 2), radius=14, fill=NUMBER_BG, outline=color, width=3)
    font = _number_font(42 if len(text) <= 2 else 30)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    draw.text(((ICON_SIZE - (right - left)) / 2 - left, (ICON_SIZE - (bottom - top)) / 2 - top), text,
              font=font, fill=color)
    return img


def make_icon_image(logo_path: Path, status: str, number: str | None = None) -> Image.Image:
    """The plain logo; or, when asked for, the usage number in the status colour."""
    if number:
        return number_icon(number, status)
    try:
        return Image.open(logo_path).convert("RGBA").resize((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
    except OSError:
        return Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (242, 107, 29, 255))


class TrayIcon:
    """Owns the pystray icon; commands come back as tuples on `commands`."""

    def __init__(self, logo_path: Path, commands: queue.Queue) -> None:
        self.logo_path = logo_path
        self.commands = commands
        self.state = TrayState()
        self._icon = None
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        if pystray is None:
            return False
        self._icon = pystray.Icon(
            "fox_usage_swap", make_icon_image(self.logo_path, "idle"), self.state.tooltip,
            menu=pystray.Menu(self._menu_items),
        )
        self._thread = threading.Thread(target=self._icon.run, daemon=True)
        self._thread.start()
        return True

    def _send(self, *command: object):
        return lambda _icon=None, _item=None: self.commands.put(command)

    def _menu_items(self):
        items = [
            pystray.MenuItem("Show / hide", self._send("toggle"), default=True),
            pystray.MenuItem("Refresh now", self._send("refresh")),
            pystray.Menu.SEPARATOR,
        ]
        for acct in self.state.accounts:
            items.append(pystray.MenuItem(
                f"Switch to {acct.label}", self._send("switch", acct.number),
                checked=lambda _i, a=acct: a.active, enabled=not acct.active, radio=True,
            ))
        if self.state.best:
            items.append(pystray.MenuItem(f"Switch to best ({self.state.best})", self._send("best")))
        if self.state.accounts:
            items.append(pystray.Menu.SEPARATOR)
        items += [
            pystray.MenuItem("Auto-switch", self._send("auto"), checked=lambda _i: self.state.auto),
            pystray.MenuItem("Floating bubble", self._send("bubble"), checked=lambda _i: self.state.bubble),
            pystray.MenuItem("Pin on top", self._send("pin"), checked=lambda _i: self.state.pinned),
            pystray.MenuItem("Add account…", self._send("add")),
            pystray.MenuItem("Settings…", self._send("settings")),
            pystray.MenuItem("Check for updates", self._send("check_updates")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._send("quit")),
        ]
        return items

    def update(self, state: TrayState) -> None:
        old = self.state
        self.state = state
        icon = self._icon
        if icon is None:
            return
        try:
            if (state.status, state.number) != (old.status, old.number):
                icon.icon = make_icon_image(self.logo_path, state.status, state.number)
            icon.title = state.tooltip[:TOOLTIP_MAX]
            icon.update_menu()
        except Exception:  # tray backend hiccups must never take the app down
            pass

    def notify(self, message: str, title: str = "FoX Usage Swap") -> None:
        if self._icon is not None:
            try:
                self._icon.notify(message, title)
            except Exception:
                pass

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
        if self._thread is not None:
            self._thread.join(TRAY_STOP_WAIT_S)       # let it take the icon off the taskbar first
            self._thread = None
