"""Monitor layout: which screen is on the right (open here) and left (maximize here)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass


@dataclass(frozen=True)
class Monitor:
    left: int
    top: int
    right: int
    bottom: int  # work area (excludes the taskbar)
    primary: bool = False

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def list_monitors() -> tuple[Monitor, ...]:
    """Work areas of all monitors, in the process's DPI coordinate space."""
    found: list[Monitor] = []
    try:
        user32 = ctypes.windll.user32
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

        def collect(handle, _dc, _rect, _data) -> bool:
            info = _MonitorInfo()
            info.cbSize = ctypes.sizeof(_MonitorInfo)
            if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                r = info.rcWork
                found.append(Monitor(r.left, r.top, r.right, r.bottom, bool(info.dwFlags & 1)))
            return True

        user32.EnumDisplayMonitors(None, None, callback_type(collect), 0)
    except (AttributeError, OSError):
        return ()
    return tuple(found)


def rightmost(monitors: tuple[Monitor, ...]) -> Monitor | None:
    return max(monitors, key=lambda m: (m.left, -m.top), default=None)


def leftmost(monitors: tuple[Monitor, ...]) -> Monitor | None:
    return min(monitors, key=lambda m: (m.left, m.top), default=None)


def virtual_bounds(monitors: tuple[Monitor, ...]) -> tuple[int, int, int, int] | None:
    if not monitors:
        return None
    return (min(m.left for m in monitors), min(m.top for m in monitors),
            max(m.right for m in monitors), max(m.bottom for m in monitors))


def fits_on(monitor: Monitor, x: int, y: int, width: int) -> bool:
    """Saved position is usable on this monitor (title bar fully on it)."""
    return monitor.left <= x and x + width <= monitor.right and monitor.top <= y <= monitor.bottom - 60


def monitor_at(monitors: tuple[Monitor, ...], x: int, y: int) -> Monitor | None:
    """Monitor containing the point, else the nearest one horizontally."""
    for m in monitors:
        if m.contains(x, y):
            return m
    return min(monitors, key=lambda m: min(abs(x - m.left), abs(x - m.right)), default=None)


def place_popup(monitors: tuple[Monitor, ...], x: int, y: int, width: int, height: int,
                anchor_top: int | None = None, margin: int = 8) -> tuple[int, int]:
    """Keep a popup on the monitor where it was opened.

    Shifts it left if it would cross that monitor's right edge, and opens it
    upward (ending at anchor_top) if it would run past the bottom.
    """
    m = monitor_at(monitors, x, y)
    if m is None:
        return x, y
    x = max(m.left + margin, min(x, m.right - width - margin))
    if y + height > m.bottom - margin:
        y = (anchor_top if anchor_top is not None else m.bottom - margin) - height
    y = max(m.top + margin, y)
    return x, y


Rect = tuple[int, int, int, int]      # x, y, width, height of a window


def monitor_of(monitors: tuple[Monitor, ...], rect: Rect) -> Monitor | None:
    """The monitor a window is on: the one holding its centre."""
    x, y, width, height = rect
    return monitor_at(monitors, x + width // 2, y + height // 2)


def clamp_to(monitor: Monitor, x: int, y: int, width: int, height: int, margin: int = 8) -> tuple[int, int]:
    """Move a window so all of it is on this monitor (top-left wins when it is too big)."""
    x = max(monitor.left + margin, min(x, monitor.right - width - margin))
    y = max(monitor.top + margin, min(y, monitor.bottom - height - margin))
    return x, y


def place_beside(monitors: tuple[Monitor, ...], anchor: Rect, width: int, height: int,
                 gap: int = 12, margin: int = 8) -> tuple[int, int]:
    """A second window next to `anchor`, on the anchor's monitor.

    To its right when that fits, else to its left, else over it; never across
    the edge onto another monitor.
    """
    ax, ay, aw, _ah = anchor
    m = monitor_of(monitors, anchor)
    if m is None:
        return ax + aw + gap, ay
    if ax + aw + gap + width <= m.right - margin:
        x = ax + aw + gap
    elif ax - gap - width >= m.left + margin:
        x = ax - gap - width
    else:
        x = ax + aw - width
    return clamp_to(m, x, ay, width, height, margin)


def place_over(monitors: tuple[Monitor, ...], anchor: Rect, width: int, height: int,
               drop: int = 0, margin: int = 8) -> tuple[int, int]:
    """A dialog centred across `anchor`, `drop` below its top, kept on the anchor's monitor."""
    ax, ay, aw, _ah = anchor
    x, y = ax + (aw - width) // 2, ay + drop
    m = monitor_of(monitors, anchor)
    return (x, max(0, y)) if m is None else clamp_to(m, x, y, width, height, margin)


def place_centered(monitors: tuple[Monitor, ...], anchor: Rect, width: int, height: int,
                   margin: int = 8) -> tuple[int, int] | None:
    """A large window in the middle (a little above it) of the anchor's monitor."""
    m = monitor_of(monitors, anchor)
    if m is None:
        return None
    return clamp_to(m, m.left + (m.width - width) // 2, m.top + (m.height - height) // 3, width, height, margin)


def on_any(monitors: tuple[Monitor, ...], x: int, y: int, width: int, height: int) -> bool:
    """A remembered spot is still fully on one of the monitors (a monitor may have been unplugged)."""
    return any(m.left <= x and x + width <= m.right and m.top <= y and y + height <= m.bottom for m in monitors)
