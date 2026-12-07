"""The account in use, shown on the right-most monitor: on its taskbar, or in the top right corner.

Windows only puts tray icons on the main monitor's taskbar, so on a second
monitor there is nothing to glance at. This is a small borderless window that
sits on top of that monitor's taskbar: for each account in use (Claude, and
Gemini when Antigravity is installed) its logo, a usage ring, the
account's name and its limits. Click it to bring the app's window back, drag it sideways to move
it along the taskbar, right-click for a menu.

It stands in for the app's window while that is away in the tray: the app
shows it when the window is hidden and hides it when the window is back.

It takes the taskbar's own colour (read from the screen beside it), so it
looks like a part of the taskbar whatever theme or taskbar program is in use.
It never takes the keyboard focus. On the taskbar it keeps itself above the
taskbar (which comes to the front whenever it is clicked) and steps aside
while something runs full screen on that monitor. Anywhere else it lies on
the desktop, behind every other window, so it never covers a program.

Some taskbars cannot be drawn over: a replacement taskbar such as
DisplayFusion's runs with a Windows privilege (UIAccess) that keeps its
windows in front of every ordinary program. There the strip docks as a tab
on the taskbar's top edge instead.

The other place is the top of the screen, towards the right corner. There it
has room to be a small panel instead of a line: one slim row per account in
use (logo, name, plan, where it is used, a bar for the 5-hour and the weekly
limit). It keeps the taskbar's colour there too.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import functools
import tkinter as tk
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from PIL import ImageGrab

import monitors
import ui_theme as t
from program_icons import PROGRAM_NAMES, PROGRAM_OF
from ui_logos import draw_logo
from ui_plan import BADGE_PAD as PLAN_PAD
from ui_plan import ICON_GAP as PLAN_GAP
from ui_plan import ICON_SIZE as PLAN_ICON
from ui_plan import draw_plan_icon
from ui_shapes import put
from ui_widgets import reset_canvas

FALLBACK_BG = "#1c1c1c"      # when the screen cannot be read: the usual dark taskbar
HEIGHT = 44                  # logical px; shrinks to fit a thinner taskbar
DOCK_HEIGHT = 44             # as a tab on top of a taskbar that cannot be drawn over
BAR_MARGIN = 4               # px of taskbar left free above and below the strip together
LARGE_FROM = 36              # height from which the large text is used
MIN_WIDTH = 150
DEFAULT_GAP = 340            # from the taskbar's right end: leaves the clock and the tray icons free
DOCK_GAP = 440               # as a tab: left of where the app's own window usually stands
TOP_GAP = 0                  # at the top: in the very corner of the screen
GAPS = {"bar": DEFAULT_GAP, "dock": DOCK_GAP, "top": TOP_GAP}
EDGE = 6                     # closest it gets to either end of the taskbar
CLICK_SLOP = 4
TICK_MS = 500
SAMPLE_ROW = 2               # px below the taskbar's top edge: above the icons, below the border line
SAMPLE_REACH = 160           # px of taskbar read on each side of the strip
LIGHT_FROM = 0.55            # taskbar brightness from which dark text is used
GWL_EXSTYLE, GA_ROOT, GW_HWNDNEXT, GW_HWNDPREV = -20, 2, 2, 3
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
HWND_TOPMOST, HWND_BOTTOM, SWP_KEEP = -1, 1, 0x0001 | 0x0002 | 0x0010      # no size, no move, no activate
MAX_ABOVE = 60               # windows looked at above the strip before giving up
MAX_WINDOWS = 400            # windows looked at when searching for a taskbar that stays in front
BAR_SLACK = 8                # px a taskbar's window may reach outside the taskbar's strip
SHELL_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")
ROW_H, ROW_GAP, ROWS_PAD = 56, 6, 6     # the rows at the top of the screen, logical px
ROWS_W = 372
BAR_W = 80                   # a limit's bar in a row
ROW_ACCENTS = {"claude": "BRAND", "gemini": "GEMINI_BLUE"}
SEPARATOR = 25               # logical px between two accounts, a thin line in the middle
LOGO_GAP = 7                 # logical px between the logo and the ring
STATUS_TOKENS = {"ok": "GREEN", "warn": "AMBER", "bad": "RED", "idle": "FAINT"}

Area = tuple[int, int, int, int]      # left, top, right, bottom


@dataclass(frozen=True)
class Part:
    label: str          # "5h"
    value: str          # "61%"
    status: str         # ok | warn | bad | idle
    pct: float | None = None    # used, for the bar in a row


@dataclass(frozen=True)
class StripView:
    name: str
    pct: float | None                  # the limit that gates the account, for the ring
    parts: tuple[Part, ...]
    note: str                          # shown instead of the parts, e.g. "sign in again"
    plan: str = ""                     # "Ultra", "Max", ... after the name
    kind: str = "claude"               # whose logo leads it: "claude" or "gemini"
    where: str = ""                    # "VSCode · Claude Code", "Antigravity App · open"
    plan_kind: str = ""                # the plan's colours ("max", "gemini_pro", ...)
    email: str = ""                    # the account's email, under the program in the rows at the top
    others: tuple[StripView, ...] = ()     # more accounts in use, drawn after this one (the Gemini one)

    def entries(self) -> tuple[StripView, ...]:
        return (self, *self.others)


@dataclass(frozen=True)
class Colors:
    """What the strip is drawn with: the taskbar's colour and text that reads on it."""
    bg: str
    text: str
    muted: str
    accent: str                              # the plan's name
    track: str
    status: tuple[tuple[str, str], ...]      # (status, colour)

    def of(self, status: str) -> str:
        return dict(self.status).get(status, self.muted)


def brightness(color: str) -> float:
    """0 (black) .. 1 (white), weighted the way the eye sees it."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def colors_on(bg: str) -> Colors:
    """Light text on a dark taskbar, dark text on a light one."""
    palette = t.PALETTES["light" if brightness(bg) >= LIGHT_FROM else "dark"]
    status = tuple((name, palette[token]) for name, token in STATUS_TOKENS.items())
    return Colors(bg=bg, text=palette["TEXT"], muted=t.mix(bg, palette["TEXT"], 0.62), accent=palette["BRAND"],
                  track=t.mix(bg, palette["TEXT"], 0.16), status=status)


def most_common(pixels: list[tuple[int, int, int]]) -> str | None:
    """The taskbar's colour from a row of its pixels (icons and borders are the minority)."""
    if not pixels:
        return None
    r, g, b = Counter(pixels).most_common(1)[0][0]
    return f"#{r:02x}{g:02x}{b:02x}"


def sample_spans(area: Area, x: int, width: int, reach: int, under: bool = False) -> tuple[tuple[int, int], ...]:
    """The stretches of taskbar on each side of the strip, as (left, right).

    Never the strip itself while it sits on the taskbar; `under`: it is docked above, so the part below it counts.
    """
    left, _top, right, _bottom = area
    if under:
        spans: tuple[tuple[int, int], ...] = ((max(left, x - reach), min(right, x + width + reach)),)
    else:
        spans = ((max(left, x - reach), max(left, x)), (min(right, x + width), min(right, x + width + reach)))
    return tuple(span for span in spans if span[1] > span[0])


def read_bar_color(area: Area, x: int, width: int, scale: float, under: bool = False) -> str | None:
    """The colour of the taskbar next to the strip, as it is on screen right now."""
    y = area[1] + SAMPLE_ROW
    pixels: list[tuple[int, int, int]] = []
    try:
        for left, right in sample_spans(area, x, width, int(SAMPLE_REACH * scale), under):
            row = ImageGrab.grab(bbox=(left, y, right, y + 1), all_screens=True).convert("RGB")
            pixels += [row.getpixel((i, 0)) for i in range(row.width)]
    except (OSError, ValueError):
        return None
    return most_common(pixels)


@functools.lru_cache(maxsize=1)
def _user32() -> ctypes.WinDLL:
    """This module's own handle on user32, so its argument types do not leak into other modules."""
    lib = ctypes.WinDLL("user32")
    lib.GetAncestor.restype, lib.GetAncestor.argtypes = wt.HWND, (wt.HWND, ctypes.c_uint)
    lib.GetWindow.restype, lib.GetWindow.argtypes = wt.HWND, (wt.HWND, ctypes.c_uint)
    lib.GetTopWindow.restype, lib.GetTopWindow.argtypes = wt.HWND, (wt.HWND,)
    lib.GetForegroundWindow.restype = wt.HWND
    lib.IsWindowVisible.argtypes = (wt.HWND,)
    lib.GetWindowRect.argtypes = (wt.HWND, ctypes.POINTER(wt.RECT))
    lib.GetClassNameW.argtypes = (wt.HWND, wt.LPWSTR, ctypes.c_int)
    lib.GetWindowLongW.argtypes = (wt.HWND, ctypes.c_int)
    lib.SetWindowLongW.argtypes = (wt.HWND, ctypes.c_int, ctypes.c_long)
    lib.SetWindowPos.argtypes = (wt.HWND, wt.HWND, *(ctypes.c_int,) * 4, ctypes.c_uint)
    lib.GetWindowBand.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
    return lib


def overlaps(a: Area, b: Area) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def is_taskbar_shaped(rect: Area, bar: Area) -> bool:
    """`rect` is a window that lies in the taskbar's strip and spans most of it (not a tooltip or a menu)."""
    slack = BAR_SLACK
    return (rect[1] >= bar[1] - slack and rect[3] <= bar[3] + slack and overlaps(rect, bar)
            and 2 * (min(rect[2], bar[2]) - max(rect[0], bar[0])) >= bar[2] - bar[0])


def top_area(display: monitors.Display, height: int) -> Area:
    """The slot along the top of the screen."""
    work = display.work
    return work.left, work.top, work.right, work.top + height


def dock_area(bar: Area, height: int) -> Area:
    """The slot on top of a taskbar that cannot be drawn over."""
    return bar[0], bar[1] - height, bar[2], bar[1]


def bar_area(display: monitors.Display | None, scale: float) -> Area | None:
    """Where the widget may sit: the taskbar, or the bottom edge of the screen when it is hidden."""
    if display is None:
        return None
    area = monitors.taskbar_area(display)
    if area is not None and area[2] - area[0] >= area[3] - area[1]:      # a horizontal taskbar
        return area
    work = display.work
    return work.left, work.bottom - int((HEIGHT + 8) * scale), work.right, work.bottom


def place(area: Area, width: int, height: int, gap: int | None, scale: float,
          edge: int | None = None) -> tuple[int, int]:
    """Top-left corner: `gap` pixels in from the area's right end (never closer than `edge`), centred across it."""
    left, top, right, bottom = area
    gap = int(DEFAULT_GAP * scale) if gap is None else gap
    edge = int(EDGE * scale) if edge is None else edge
    x = max(left + edge, min(right - gap - width, right - edge - width))
    return x, top + max(0, (bottom - top - height) // 2)


def gap_after_drag(area: Area, x: int, width: int) -> int:
    """The distance from the right end to remember after the widget was dragged to `x`."""
    return max(0, area[2] - (x + width))


class TaskbarStrip(tk.Toplevel):
    def __init__(self, root: tk.Misc, ui: t.Ui, *, on_click: Callable[[], None],
                 on_menu: Callable[[int, int], None], on_moved: Callable[[int], None], gap: int | None,
                 top: bool = False, wanted: bool = True) -> None:
        super().__init__(root)
        self.top = top                         # at the top of the screen instead of on the taskbar
        self.wanted = wanted                   # False while the app's own window is on screen
        self.ui, self.on_click, self.on_menu, self.on_moved = ui, on_click, on_menu, on_moved
        self.gap = gap
        self.view: StripView | None = None
        self.area: Area | None = None          # where the strip may sit: the taskbar, or the slot on top of it
        self.bar: Area | None = None           # the taskbar itself
        self.spot = "bar"                      # "bar": on the taskbar, "dock": on its top edge, "top": top of the screen
        self.bounds: Area | None = None
        self.w, self.h = int(MIN_WIDTH * ui.s), int(HEIGHT * ui.s)
        self.colors = colors_on(FALLBACK_BG)
        self._press: tuple[int, int] | None = None
        self._job: str | None = None
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=self.colors.bg)
        self.canvas = tk.Canvas(self, width=self.w, height=self.h, bg=self.colors.bg, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.update_idletasks()
        self._no_focus()
        self._locate()
        self._tick()

    # ----- Windows -----
    def _hwnd(self) -> int:
        return _user32().GetAncestor(self.winfo_id(), GA_ROOT) or self.winfo_id()

    def _no_focus(self) -> None:
        """No taskbar button, and a click never takes the keyboard away from the app in use."""
        try:
            user32, hwnd = _user32(), self._hwnd()
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        except (AttributeError, OSError):
            pass

    @staticmethod
    def _rect(hwnd: int) -> Area | None:
        rect = wt.RECT()
        if not _user32().GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        return rect.left, rect.top, rect.right, rect.bottom

    def _full_screen_app(self) -> bool:
        """Something that is not the desktop fills this monitor."""
        if self.bounds is None:
            return False
        try:
            user32 = _user32()
            hwnd = user32.GetForegroundWindow()
            if not hwnd or hwnd == self._hwnd():
                return False
            name = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, name, 64)
            rect = None if name.value in SHELL_CLASSES else self._rect(hwnd)
            return rect is not None and monitors.covers(rect, self.bounds)
        except (AttributeError, OSError):
            return False

    def _out_of_reach(self, bar: Area) -> bool:
        """The taskbar belongs to a program whose windows Windows keeps in front of ordinary ones."""
        try:
            user32, mine, band = _user32(), wt.DWORD(), wt.DWORD()
            if not user32.GetWindowBand(self._hwnd(), ctypes.byref(mine)):
                return False
            hwnd = user32.GetTopWindow(None)
            for _ in range(MAX_WINDOWS):
                if not hwnd:
                    return False
                rect = self._rect(hwnd) if user32.IsWindowVisible(hwnd) else None
                if rect is not None and is_taskbar_shaped(rect, bar) and \
                        user32.GetWindowBand(hwnd, ctypes.byref(band)) and band.value > mine.value:
                    return True
                hwnd = user32.GetWindow(hwnd, GW_HWNDNEXT)
        except (AttributeError, OSError):
            pass
        return False

    def _covered(self) -> bool:
        """Some window (the taskbar, once it has been clicked) is in front of the strip."""
        try:
            user32 = _user32()
            mine = (self.winfo_x(), self.winfo_y(), self.winfo_x() + self.w, self.winfo_y() + self.h)
            hwnd = user32.GetWindow(self._hwnd(), GW_HWNDPREV)
            for _ in range(MAX_ABOVE):
                if not hwnd:
                    return False
                rect = self._rect(hwnd) if user32.IsWindowVisible(hwnd) else None
                if rect is not None and overlaps(rect, mine):
                    return True
                hwnd = user32.GetWindow(hwnd, GW_HWNDPREV)
        except (AttributeError, OSError):
            pass
        return False

    def _keep_layer(self) -> None:
        """On the taskbar: come back in front of it after it was clicked. Elsewhere: stay behind other windows."""
        if self.spot != "bar" or self._covered():
            self._layer()

    def _layer(self) -> None:
        """In front of everything on the taskbar; anywhere else on the desktop, behind every other window."""
        on_bar = self.spot == "bar"
        try:
            self.attributes("-topmost", on_bar)
            _user32().SetWindowPos(self._hwnd(), wt.HWND(HWND_TOPMOST if on_bar else HWND_BOTTOM), 0, 0, 0, 0, SWP_KEEP)
        except (AttributeError, OSError, tk.TclError):
            pass

    def _hidden(self) -> bool:
        return self.area is None or self.view is None or not self.wanted or self._full_screen_app()

    def _appear(self) -> None:
        self.deiconify()
        self.update_idletasks()          # Tk brings a window to the front as it maps it: do that first
        self._layer()

    def set_wanted(self, wanted: bool) -> None:
        """The app's window went to the tray (True) or came back (False)."""
        if wanted == self.wanted:
            return
        self.wanted = wanted
        if self._hidden():
            self.withdraw()
        else:
            self._appear()

    def _match_bar(self) -> bool:
        """Take the taskbar's colour again; True when it changed (theme switch, another taskbar)."""
        if self.bar is None:
            return False
        bg = read_bar_color(self.bar, self.winfo_x(), self.w, self.ui.s, under=self.spot != "bar")
        if bg is None or bg == self.colors.bg:
            return False
        self.colors = colors_on(bg)
        return True

    # ----- place -----
    def _gap(self) -> int:
        if self.gap is not None:
            return self.gap
        return int(GAPS[self.spot] * self.ui.s)

    def _edge(self) -> int:
        """How close the strip may get to either end: right into the corner at the top of the screen."""
        return 0 if self.spot == "top" else int(EDGE * self.ui.s)

    def rect(self) -> Area | None:
        """Where the strip is on screen (left, top, right, bottom)."""
        if self.area is None:
            return None
        x, y = place(self.area, self.w, self.h, self._gap(), self.ui.s, self._edge())
        return x, y, x + self.w, y + self.h

    def _locate(self) -> None:
        """Find the taskbar again (a monitor may have been plugged in, or another taskbar program started)."""
        s = self.ui.s
        display = monitors.rightmost_display(monitors.list_displays())
        self.bounds = display.bounds if display is not None else None
        self.bar = bar_area(display, s)
        if display is None or self.bar is None:
            self.area = None
            return
        self.spot = "top" if self.top else "dock" if self._out_of_reach(self.bar) else "bar"
        if self.spot == "top":
            self.h = self._rows_height()
            self.area = top_area(display, self.h)
        elif self.spot == "dock":
            self.h = int(DOCK_HEIGHT * s)
            self.area = dock_area(self.bar, self.h)
        else:
            self.h = max(int(20 * s), min(int(HEIGHT * s), self.bar[3] - self.bar[1] - int(BAR_MARGIN * s)))
            self.area = self.bar
        x, y = place(self.area, self.w, self.h, self._gap(), s, self._edge())
        self.geometry(f"{self.w}x{self.h}+{x}+{y}")

    def _tick(self) -> None:
        if not self.winfo_exists():
            return
        hidden = self._hidden()
        if self._press is None:
            before = (self.area, self.h, self.spot)
            self._locate()
            recolored = not hidden and self._match_bar()        # a full-screen app is not the taskbar
            if ((self.area, self.h, self.spot) != before or recolored) and self.view is not None:
                self._draw(self.view)
            if self.spot != before[2] and not hidden and self.state() != "withdrawn":
                self._layer()
        if hidden:
            self.withdraw()
        elif self.state() == "withdrawn":
            self._appear()
        else:
            self._keep_layer()
        self._job = self.after(TICK_MS, self._tick)

    def destroy(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        super().destroy()

    # ----- content -----
    def show(self, view: StripView) -> bool:
        if view == self.view:
            return False
        self.view = view
        self._match_bar()
        self._draw(view)
        if self.state() == "withdrawn" and not self._hidden():
            self._appear()
        return True

    def _sizes(self) -> dict[str, float]:
        """Fonts and sizes for the strip's height: large text when there is room."""
        s, f, h = self.ui.s, self.ui.fonts, self.h
        large = h >= LARGE_FROM * s
        name_font, text_font, ring_font = (f.title, f.name, f.strong) if large else (f.strong, f.small, f.tiny)
        return {"large": large, "name_font": name_font, "text_font": text_font, "ring_font": ring_font,
                "ring": h - (10 if large else 6) * s, "logo": 18 if large else 14,
                "gap": (12 if large else 8) * s}

    def _pieces(self, view: StripView) -> list[tuple[str, str]]:
        """The text after the name: plan, then each limit (or the note), with their colours."""
        colors = self.colors
        pieces = [(f"{view.plan}   ", colors.accent)] if view.plan else []
        pieces += [(view.note, colors.muted)] if view.note else []
        for part in ([] if view.note else view.parts):
            pieces += [(f"{part.label} ", colors.muted), (f"{part.value}   ", colors.of(part.status))]
        if pieces and pieces[-1][0].endswith("   "):
            text, color = pieces[-1]
            pieces[-1] = (text.rstrip(), color)
        return pieces

    def _entry_width(self, view: StripView, z: dict) -> float:
        s, text_font = self.ui.s, z["text_font"]
        pieces = self._pieces(view)
        detail_w = sum(text_font.measure(text) for text, _color in pieces)
        return ((z["logo"] + LOGO_GAP) * s + z["ring"] + z["gap"] + z["name_font"].measure(view.name)
                + (z["gap"] + detail_w if pieces else 0))

    def _draw_entry(self, view: StripView, x: float, z: dict) -> None:
        """One account: logo, usage ring (with the number when large), name, plan and limits."""
        c, s, h, colors = self.canvas, self.ui.s, self.h, self.colors
        x += draw_logo(c, self.ui, x, h / 2, view.kind, z["logo"]) + LOGO_GAP * s
        ring = z["ring"]
        color = colors.of(t.usage_status(view.pct))
        put(c, x, (h - ring) / 2, self.ui.shapes.ring(ring, max(3, 4 * s), view.pct or 0, color, colors.track))
        if z["large"]:               # a small ring has no room for a number, and the limits follow anyway
            number = "—" if view.pct is None else f"{view.pct:.0f}"
            c.create_text(x + ring / 2, h / 2, text=number, fill=colors.text, font=z["ring_font"])
        x += ring + z["gap"]
        c.create_text(x, h / 2, text=view.name, anchor="w", fill=colors.text, font=z["name_font"])
        x += z["name_font"].measure(view.name) + z["gap"]
        for text, fill in self._pieces(view):
            c.create_text(x, h / 2, text=text, anchor="w", fill=fill, font=z["text_font"])
            x += z["text_font"].measure(text)

    # ----- rows, at the top of the screen -----
    def _rows_height(self) -> int:
        n = len(self.view.entries()) if self.view is not None else 1
        return int((2 * ROWS_PAD + n * ROW_H + (n - 1) * ROW_GAP) * self.ui.s)

    def _palette(self) -> dict[str, str]:
        """The theme that reads on the strip's background."""
        return t.PALETTES["light" if brightness(self.colors.bg) >= LIGHT_FROM else "dark"]

    def _row_plan(self, view: StripView, x: float, cy: float) -> None:
        """The plan in a small tinted pill with its icon, the same for Claude and Gemini plans."""
        s, f, pal = self.ui.s, self.ui.fonts, self._palette()
        fg_token, bg_token = t.PLAN_TOKENS.get(view.plan_kind, ("BRAND", "BRAND_SOFT"))
        label = view.plan.upper()
        width = f.tiny.measure(label) + (2 * PLAN_PAD + PLAN_ICON + PLAN_GAP) * s
        put(self.canvas, x, cy - 8 * s, self.ui.shapes.rounded(width, 16 * s, 5 * s, pal[bg_token]))
        draw_plan_icon(self.canvas, self.ui, x + PLAN_PAD * s, cy, view.plan_kind, pal[fg_token])
        self.canvas.create_text(x + (PLAN_PAD + PLAN_ICON + PLAN_GAP) * s, cy, text=label, anchor="w",
                                fill=pal[fg_token], font=f.tiny)

    def _plan_width(self, view: StripView) -> float:
        if not view.plan:
            return 0
        return self.ui.fonts.tiny.measure(view.plan.upper()) + (2 * PLAN_PAD + PLAN_ICON + PLAN_GAP) * self.ui.s

    def _row_bars(self, view: StripView, x: float, right: float, cy: float) -> None:
        """5h and 7d as short bars with the figure after them; or the note when there are none."""
        c, s, f, colors = self.canvas, self.ui.s, self.ui.fonts, self.colors
        parts = [p for p in view.parts if p.label in ("5h", "7d")][:2] or list(view.parts[:2])
        if view.note or not parts:
            c.create_text(right, cy, text=view.note, anchor="e", fill=colors.muted, font=f.small)
            return
        bar_h = 5 * s
        for j, part in enumerate(parts):
            y = cy + (j - (len(parts) - 1) / 2) * 17 * s
            c.create_text(x, y, text=part.label, anchor="w", fill=colors.muted, font=f.tiny)
            put(c, x + 18 * s, y - bar_h / 2, self.ui.shapes.rounded(BAR_W * s, bar_h, bar_h / 2, colors.track))
            fill = max(bar_h, BAR_W * s * min(100.0, part.pct or 0) / 100)
            put(c, x + 18 * s, y - bar_h / 2, self.ui.shapes.rounded(fill, bar_h, bar_h / 2, colors.of(part.status)))
            c.create_text(right, y, text=part.value, anchor="e", fill=colors.of(part.status), font=f.strong)

    def _draw_row(self, view: StripView, x: float, y: float, w: float) -> None:
        c, s, f, colors, pal = self.canvas, self.ui.s, self.ui.fonts, self.colors, self._palette()
        h, cy = ROW_H * s, y + ROW_H * s / 2
        put(c, x, y, self.ui.shapes.rounded(w, h, 12 * s, t.mix(colors.bg, colors.text, 0.07)))
        put(c, x + 5 * s, y + h * 0.22, self.ui.shapes.rounded(3 * s, h * 0.56, 1.5 * s, pal[ROW_ACCENTS[view.kind]]))
        program_kind = PROGRAM_OF.get(view.kind, "vscode")
        draw_logo(c, self.ui, x + 15 * s, cy, program_kind, 30)
        tx, bars_x, right = x + 55 * s, x + w - (BAR_W + 66) * s, x + w - 12 * s
        plan_w = self._plan_width(view) + 7 * s if view.plan else 0
        title = t.ellipsize(f.name, PROGRAM_NAMES[program_kind], bars_x - tx - 10 * s - plan_w)
        c.create_text(tx, cy - 9 * s, text=title, anchor="w", fill=colors.text, font=f.name)
        if view.plan:
            self._row_plan(view, tx + f.name.measure(title) + 7 * s, cy - 9 * s)
        c.create_text(tx, cy + 11 * s, text=t.ellipsize(f.small, view.email or view.name, bars_x - tx - 10 * s),
                      anchor="w", fill=colors.muted, font=f.small)
        self._row_bars(view, bars_x, right, cy)

    def _draw_rows(self, view: StripView) -> None:
        """At the top of the screen: one slim row per account in use, Claude first."""
        s = self.ui.s
        self.h = self._rows_height()
        self.w = int(ROWS_W * s)
        self._clear()
        y, pad = ROWS_PAD * s, ROWS_PAD * s
        for entry in view.entries():
            self._draw_row(entry, pad, y, self.w - 2 * pad)
            y += (ROW_H + ROW_GAP) * s
        self._place()

    def _clear(self) -> None:
        c, colors = self.canvas, self.colors
        reset_canvas(c)
        self.configure(bg=colors.bg)
        c.configure(width=self.w, height=self.h, bg=colors.bg)
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<ButtonRelease-3>", lambda e: self.on_menu(e.x_root, e.y_root))

    def _place(self) -> None:
        if self.area is not None:
            px, py = place(self.area, self.w, self.h, self._gap(), self.ui.s, self._edge())
            self.geometry(f"{self.w}x{self.h}+{px}+{py}")

    def _draw(self, view: StripView) -> None:
        """One line: each account in use one after the other, a thin line between them.
        At the top of the screen: a row per account instead."""
        if self.spot == "top":
            self._draw_rows(view)
            return
        c, s, colors, h = self.canvas, self.ui.s, self.colors, self.h
        z = self._sizes()
        pad, sep = 10 * s, SEPARATOR * s
        widths = [self._entry_width(entry, z) for entry in view.entries()]
        self.w = int(max(MIN_WIDTH * s, 2 * pad + sum(widths) + sep * (len(widths) - 1)))
        self._clear()
        x = pad
        for i, (entry, width) in enumerate(zip(view.entries(), widths)):
            if i:
                c.create_line(x + sep / 2, h * 0.25, x + sep / 2, h * 0.75, fill=colors.track, width=max(1, s))
                x += sep
            self._draw_entry(entry, x, z)
            x += width
        self._place()

    # ----- click / drag along the taskbar -----
    def _on_press(self, event: tk.Event) -> None:
        self._press = (event.x_root, self.winfo_x())

    def _on_drag(self, event: tk.Event) -> None:
        if self._press is None or self.area is None:
            return
        start, window_x = self._press
        edge = self._edge()
        x = max(self.area[0] + edge, min(window_x + event.x_root - start, self.area[2] - edge - self.w))
        self.geometry(f"+{x}+{self.winfo_y()}")

    def _on_release(self, event: tk.Event) -> None:
        press, self._press = self._press, None
        if press is None:
            return
        if abs(event.x_root - press[0]) <= CLICK_SLOP:
            self.on_click()
        elif self.area is not None:
            self.gap = gap_after_drag(self.area, self.winfo_x(), self.w)
            self.on_moved(self.gap)
