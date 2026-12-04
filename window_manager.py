"""Window placement rules for a two-monitor desk.

* The window always opens on the right-most monitor (at its remembered spot
  if that spot is on that monitor, else its bottom-right corner).
* Maximize (button or title-bar double-click) does not go full screen: the
  window stays where it is (same monitor, same left/right position, same
  width) and stretches to the full height of the screen. Maximize again
  restores its previous height and position.
* The normal (not maximized) position and height are reported back so the
  app can remember them.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import re
import time
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import monitors as mon

_GEOMETRY = re.compile(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$")
EDGE_GAP = 24
CORNER_INSET = 8      # Windows 11 draws a window this much inside its frame: makes up for it at the screen's edge
FRAME_ALLOWANCE = 48  # title bar + borders, logical px (Tk heights exclude them)
STARTUP_GUARD_S = 4.0


@dataclass(frozen=True)
class Geometry:
    width: int
    height: int
    x: int
    y: int

    def to_tk(self) -> str:
        return f"{self.width}x{self.height}+{self.x}+{self.y}"


def parse_geometry(text: str) -> Geometry | None:
    match = _GEOMETRY.match(text)
    if not match:
        return None
    w, h, x, y = match.groups()
    return Geometry(int(w), int(h), int(x.replace("+", "")), int(y.replace("+", "")))


def window_rect(window: tk.Misc) -> mon.Rect:
    """Where a top-level window is (or will be, while it is hidden in the tray): x, y, width, height."""
    window.update_idletasks()
    if window.winfo_ismapped() and window.winfo_width() > 1:
        return window.winfo_rootx(), window.winfo_rooty(), window.winfo_width(), window.winfo_height()
    asked = parse_geometry(window.winfo_toplevel().geometry())
    if asked is not None and asked.width > 1:
        return asked.x, asked.y, asked.width, asked.height
    return window.winfo_rootx(), window.winfo_rooty(), max(1, window.winfo_width()), max(1, window.winfo_height())


def frame_allowance(scale: float) -> int:
    """Title bar and borders in pixels, for windows whose Tk size leaves them out."""
    return int(FRAME_ALLOWANCE * scale)


def max_client_height(monitor: mon.Monitor, scale: float) -> int:
    """Tallest window body that keeps the whole window (frame included) on the work area."""
    return monitor.height - int((2 * EDGE_GAP + FRAME_ALLOWANCE) * scale)


def initial_geometry(monitors: tuple[mon.Monitor, ...], width: int, height: int,
                     saved_x: int | None, saved_y: int | None, scale: float) -> Geometry:
    """Where to open: remembered spot on the right monitor, else the very top right corner of it."""
    right = mon.rightmost(monitors)
    if right is None:
        return Geometry(width, height, int(EDGE_GAP * scale), int(EDGE_GAP * scale))
    height = min(height, max_client_height(right, scale))
    bottom = right.bottom - int((EDGE_GAP + FRAME_ALLOWANCE) * scale)
    if saved_x is not None and saved_y is not None and mon.fits_on(right, saved_x, saved_y, width):
        y = min(saved_y, bottom - height)
        return Geometry(width, height, saved_x, max(right.top, y))
    return Geometry(width, height, right.right - width - int(CORNER_INSET * scale), right.top)


@dataclass(frozen=True)
class FrameMetrics:
    """Window-frame sizes in pixels (Windows 11 has invisible resize borders)."""
    inset_left: int     # invisible border left of the visible frame
    inset_bottom: int   # invisible border below the visible frame
    nonclient_h: int    # outer window height minus Tk client height


def dock_geometry(monitor: mon.Monitor, current: Geometry, frame: FrameMetrics) -> Geometry:
    """Same x and width as now, stretched to the monitor's full work-area height."""
    height = monitor.height + frame.inset_bottom - frame.nonclient_h
    min_x = monitor.left - frame.inset_left
    max_x = monitor.right - current.width - frame.inset_left
    x = min(max(current.x, min_x), max(min_x, max_x))
    return Geometry(current.width, max(200, height), x, monitor.top)


def measure_frame(root: tk.Tk, scale: float) -> FrameMetrics:
    fallback = FrameMetrics(round(7 * scale), round(7 * scale), round((FRAME_ALLOWANCE - 9) * scale))
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        outer, visible = wt.RECT(), wt.RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(outer)):
            return fallback
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(visible), ctypes.sizeof(visible)) != 0:
            return fallback
        client_h = root.winfo_height()
        if client_h <= 1:
            return fallback
        return FrameMetrics(
            inset_left=max(0, visible.left - outer.left),
            inset_bottom=max(0, outer.bottom - visible.bottom),
            nonclient_h=max(0, (outer.bottom - outer.top) - client_h),
        )
    except (AttributeError, OSError):
        return fallback


class WindowManager:
    def __init__(self, root: tk.Tk, scale: float, on_normal_change: Callable[[Geometry], None]) -> None:
        self.root = root
        self.scale = scale
        self.on_normal_change = on_normal_change
        self.monitors = mon.list_monitors()
        self.normal: Geometry | None = None   # last undocked place (right monitor)
        self.docked: Geometry | None = None   # set while docked on the left edge
        self._busy = False
        self._startup_until = time.monotonic() + STARTUP_GUARD_S
        root.bind("<Configure>", self._on_configure, add="+")

    def place_initial(self, width: int, height: int, saved_x: int | None, saved_y: int | None) -> None:
        self.monitors = mon.list_monitors() or self.monitors
        geo = initial_geometry(self.monitors, width, height, saved_x, saved_y, self.scale)
        self.normal = geo
        self.root.geometry(geo.to_tk())

    def set_height(self, height: int) -> None:
        """Resize to fit content (never while docked), keeping the window on its monitor."""
        if self.docked is not None or self.normal is None:
            return
        geo = self.normal
        here = self._monitor_of(geo)
        if here is not None:
            height = min(height, max_client_height(here, self.scale))
            bottom = here.bottom - int((EDGE_GAP + FRAME_ALLOWANCE) * self.scale)
            y = min(geo.y, bottom - height)
            geo = Geometry(geo.width, height, geo.x, max(here.top, y))
        else:
            geo = Geometry(geo.width, height, geo.x, geo.y)
        self.normal = geo
        self.root.geometry(geo.to_tk())

    def _monitor_of(self, geo: Geometry) -> mon.Monitor | None:
        self.monitors = mon.list_monitors() or self.monitors
        return mon.monitor_at(self.monitors, geo.x + geo.width // 2, geo.y + 20)

    def set_width(self, width: int) -> None:
        """Change the window width (size setting), keeping its right edge where it was."""
        if self.normal is None:
            return
        self.docked = None
        geo = self.normal
        x = geo.x + geo.width - width
        here = self._monitor_of(geo)
        if here is not None:
            x = max(here.left, min(x, here.right - width))
        self.normal = Geometry(width, geo.height, x, geo.y)
        self._apply(self.normal)

    def move_to(self, x: int, y: int) -> None:
        """Put the window somewhere else (not while it is stretched to full height) and remember the place."""
        if self.docked is not None or self.normal is None:
            return
        self.normal = Geometry(self.normal.width, self.normal.height, x, y)
        self._apply(self.normal)
        self.on_normal_change(self.normal)

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def toggle_dock(self) -> None:
        if self.docked is None:
            self._dock()
        else:
            self._undock()

    def _on_configure(self, event: tk.Event) -> None:
        if event.widget is not self.root or self._busy:
            return
        state = self.root.state()
        if state == "zoomed":
            self._busy = True
            self.root.state("normal")
            if time.monotonic() < self._startup_until:
                # Nobody maximizes in the first seconds: undo a zoom Windows applied on its own.
                target = self.normal
                self.root.after_idle(lambda: self._apply(target))
            else:
                self.root.after_idle(self.toggle_dock)
            return
        if state != "normal":
            return
        geo = parse_geometry(self.root.geometry())
        if geo is None:
            return
        if self.docked is not None:
            if abs(geo.x - self.docked.x) + abs(geo.y - self.docked.y) <= 4:
                return  # still docked; never remember the docked spot as "normal"
            self.docked = None  # user dragged it away from the edge
        if geo != self.normal:
            self.normal = geo
            self.on_normal_change(geo)

    def _dock(self) -> None:
        self.monitors = mon.list_monitors() or self.monitors
        if self.normal is None or not self.monitors:
            self._done_moving()
            return
        cx = self.normal.x + self.normal.width // 2
        cy = self.normal.y + 20
        here = next((m for m in self.monitors if m.contains(cx, cy)), mon.rightmost(self.monitors))
        self.docked = dock_geometry(here, self.normal, measure_frame(self.root, self.scale))
        self._apply(self.docked)

    def _undock(self) -> None:
        self.docked = None
        self._apply(self.normal)

    def _apply(self, target: Geometry | None) -> None:
        self._busy = True
        if target is not None:
            self.root.geometry(target.to_tk())
        self.root.after(300, self._done_moving)

    def _done_moving(self) -> None:
        self._busy = False
