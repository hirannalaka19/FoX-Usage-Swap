"""Floating usage bubble: a small always-on-top ring showing the account in use.

Drag it anywhere. Click it to open the app. Right-click hides it.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import monitors
import ui_theme as t
from ui_shapes import put
from ui_widgets import reset_canvas
from window_manager import window_rect

SIZE = 78
CLICK_SLOP = 4
TRANSPARENT = "#010203"      # colour Windows treats as see-through for this window


@dataclass(frozen=True)
class BubbleView:
    pct: float | None
    label: str               # "5h" / "7d"
    name: str
    theme: str


def default_position(size: int, scale: float, anchor: monitors.Rect | None = None,
                     screens: tuple[monitors.Monitor, ...] | None = None) -> tuple[int, int]:
    """Top-right corner of the monitor the main window is on (the right-most one without a window)."""
    screens = monitors.list_monitors() if screens is None else screens
    screen = monitors.monitor_of(screens, anchor) if anchor else monitors.rightmost(screens)
    if screen is None:
        return 80, 80
    return screen.right - size - int(36 * scale), screen.top + int(120 * scale)


def start_position(size: int, scale: float, saved: tuple[int | None, int | None], anchor: monitors.Rect | None,
                   screens: tuple[monitors.Monitor, ...] | None = None) -> tuple[int, int]:
    """The remembered spot while it is still on a monitor, else the default corner."""
    screens = monitors.list_monitors() if screens is None else screens
    x, y = saved
    if x is not None and y is not None and (not screens or monitors.on_any(screens, x, y, size, size)):
        return x, y
    return default_position(size, scale, anchor, screens)


class Bubble(tk.Toplevel):
    def __init__(self, root: tk.Misc, ui: t.Ui, *, on_click: Callable[[], None],
                 on_moved: Callable[[int, int], None], on_close: Callable[[], None],
                 position: tuple[int | None, int | None]) -> None:
        super().__init__(root)
        self.ui, self.on_click, self.on_moved, self.on_close = ui, on_click, on_moved, on_close
        self.size = int(SIZE * ui.s)
        self.view: BubbleView | None = None
        self._press: tuple[int, int, int, int] | None = None
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=TRANSPARENT)
        try:
            self.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self, width=self.size, height=self.size, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack()
        x, y = start_position(self.size, ui.s, position, window_rect(root))
        self.geometry(f"{self.size}x{self.size}+{x}+{y}")
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonRelease-3>", lambda _e: self.on_close())

    def show(self, view: BubbleView) -> bool:
        if view == self.view:
            return False
        self.view = view
        c, s, f, shapes, d = self.canvas, self.ui.s, self.ui.fonts, self.ui.shapes, self.size
        reset_canvas(c)
        # reset_canvas dropped the canvas-level bindings' commands with the rest: bind again.
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<ButtonRelease-3>", lambda _e: self.on_close())
        put(c, 0, 0, shapes.circle(d, t.SURFACE))
        inset = 5 * s
        color = t.FAINT if view.pct is None else t.usage_color(view.pct)
        put(c, inset, inset, shapes.ring(d - 2 * inset, 6 * s, view.pct or 0, color, t.TRACK))
        text = "—" if view.pct is None else f"{view.pct:.0f}%"
        c.create_text(d / 2, d / 2 - 5 * s, text=text, fill=t.TEXT, font=f.gauge)
        c.create_text(d / 2, d / 2 + 13 * s, text=view.label, fill=t.MUTED, font=f.tiny)
        return True

    # ----- drag / click -----
    def _on_press(self, event: tk.Event) -> None:
        self._press = (event.x_root, event.y_root, self.winfo_x(), self.winfo_y())

    def _on_drag(self, event: tk.Event) -> None:
        if self._press is None:
            return
        px, py, wx, wy = self._press
        self.geometry(f"+{wx + event.x_root - px}+{wy + event.y_root - py}")

    def _on_release(self, event: tk.Event) -> None:
        press, self._press = self._press, None
        if press is None:
            return
        moved = abs(event.x_root - press[0]) + abs(event.y_root - press[1])
        if moved <= CLICK_SLOP:
            self.on_click()
        else:
            self.on_moved(self.winfo_x(), self.winfo_y())
