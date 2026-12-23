"""Widgets drawn on canvases: buttons with tooltips, toggles, menu, dialog, toast."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import monitors
import ui_theme as t
from ui_shapes import hold, put, release
from window_manager import frame_allowance, window_rect

TOAST_MS = 2600
TOAST_LINE_MS = 1600             # extra time for each further line of a longer message
TOAST_MAX_LINES = 3
TOOLTIP_DELAY_MS = 550

ICON_CHECK = ""
ICON_INFO = ""
ICON_WARN = ""


def reset_canvas(canvas: tk.Canvas) -> None:
    """Clear a canvas for redrawing in place.

    Also removes the Tcl commands left by earlier tag bindings; without this a
    canvas that is redrawn every minute would collect them forever. Only use it
    on canvases whose bindings are all tag bindings, with no pending `after`.
    """
    canvas.delete("all")
    for name in list(getattr(canvas, "_tclCommands", None) or ()):
        try:
            canvas.deletecommand(name)
        except tk.TclError:
            pass
    release(canvas)


class Tooltips:
    """One small hint window, shown after the pointer rests on a control."""

    def __init__(self, root: tk.Misc, ui: t.Ui) -> None:
        self.root, self.ui = root, ui
        self._job: str | None = None
        self._win: tk.Toplevel | None = None

    def schedule(self, text: str) -> None:
        self.hide()
        self._job = self.root.after(TOOLTIP_DELAY_MS, lambda: self._show(text))

    def _show(self, text: str) -> None:
        self._job = None
        s, f = self.ui.s, self.ui.fonts
        width = int(f.small.measure(text) + 20 * s)
        height = int(26 * s)
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        c = tk.Canvas(win, width=width, height=height, bg=t.BG, highlightthickness=0)
        c.pack()
        put(c, 0, 0, self.ui.shapes.rounded(width, height, 6 * s, t.SURFACE_3, t.EDGE, 1))
        c.create_text(width / 2, height / 2, text=text, fill=t.TEXT, font=f.small)
        px, py = self.root.winfo_pointerxy()
        x, y = monitors.place_popup(monitors.list_monitors(), px + int(12 * s), py + int(20 * s),
                                    width, height, anchor_top=py - int(8 * s))
        win.geometry(f"+{x}+{y}")
        self._win = win

    def hide(self) -> None:
        if self._job is not None:
            self.root.after_cancel(self._job)
            self._job = None
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None


def tooltips_for(widget: tk.Misc) -> Tooltips | None:
    return getattr(widget._root(), "fox_tooltips", None)


def hover_bind(canvas: tk.Canvas, tag: str, *, tip: str | None = None, cursor: str = "hand2",
               on_enter: Callable[[], None] | None = None,
               on_leave: Callable[[], None] | None = None) -> None:
    """Pointer cursor, optional tooltip and hover callbacks for all items with `tag`."""
    def enter(_e: tk.Event) -> None:
        canvas.configure(cursor=cursor)
        if on_enter:
            on_enter()
        tips = tooltips_for(canvas)
        if tip and tips:
            tips.schedule(tip)

    def leave(_e: tk.Event) -> None:
        canvas.configure(cursor="")
        if on_leave:
            on_leave()
        tips = tooltips_for(canvas)
        if tips:
            tips.hide()

    canvas.tag_bind(tag, "<Enter>", enter)
    canvas.tag_bind(tag, "<Leave>", leave)


@dataclass(frozen=True)
class ButtonItems:
    bg: int
    icon: int | None
    label: int | None


def canvas_button(
    canvas: tk.Canvas, ui: t.Ui, box: tuple[float, float, float, float], *, tag: str,
    command: Callable[[], None], label: str | None = None, icon: str | None = None,
    fg: str | None = None, bg: str | None = None, hover: str | None = None,
    radius: float | None = None, font=None, tip: str | None = None,
) -> ButtonItems:
    """Rounded button with hover state and optional tooltip. Returns its item ids."""
    fonts, shapes = ui.fonts, ui.shapes
    fg, bg, hover = fg or t.TEXT, bg or t.SURFACE_2, hover or t.SURFACE_3
    radius = 8 * ui.s if radius is None else radius
    x1, y1, x2, y2 = box
    normal_img = shapes.rounded(x2 - x1, y2 - y1, radius, bg)
    hover_img = shapes.rounded(x2 - x1, y2 - y1, radius, hover)
    bg_id = put(canvas, x1, y1, normal_img, tags=(tag,))
    hold(canvas, hover_img)
    font = font or fonts.strong
    cy = (y1 + y2) / 2
    icon_w = fonts.icon_small.measure(icon) if icon else 0
    label_w = font.measure(label) if label else 0
    gap = 6 * ui.s if icon and label else 0
    x = (x1 + x2 - icon_w - gap - label_w) / 2
    icon_id = label_id = None
    if icon:
        icon_id = canvas.create_text(x, cy, text=icon, anchor="w", fill=fg, font=fonts.icon_small, tags=(tag,))
    if label:
        label_id = canvas.create_text(x + icon_w + gap, cy, text=label, anchor="w", fill=fg, font=font, tags=(tag,))
    pressed_img = hold(canvas, shapes.rounded(x2 - x1, y2 - y1, radius, t.mix(hover, t.TEXT, 0.14)))
    hover_bind(canvas, tag, tip=tip,
               on_enter=lambda: canvas.itemconfigure(bg_id, image=hover_img),
               on_leave=lambda: canvas.itemconfigure(bg_id, image=normal_img))

    def press(_e: tk.Event) -> None:
        canvas.itemconfigure(bg_id, image=pressed_img)

    def click(_e: tk.Event) -> None:
        tips = tooltips_for(canvas)
        if tips:
            tips.hide()
        if canvas.winfo_exists() and canvas.type(bg_id):
            canvas.itemconfigure(bg_id, image=hover_img)
        command()

    canvas.tag_bind(tag, "<ButtonPress-1>", press)
    canvas.tag_bind(tag, "<ButtonRelease-1>", click)
    return ButtonItems(bg=bg_id, icon=icon_id, label=label_id)


def draw_toggle(canvas: tk.Canvas, ui: t.Ui, x_right: float, cy: float, on: bool, *,
                tag: str, command: Callable[[], None]) -> None:
    """On/off switch whose right edge is at x_right."""
    s = ui.s
    w, h = 40 * s, 22 * s
    x1, y1 = x_right - w, cy - h / 2
    put(canvas, x1, y1, ui.shapes.rounded(w, h, h / 2, t.BRAND_SOLID if on else t.SURFACE_3), tags=(tag,))
    knob = h - 6 * s
    kx = x1 + (w - knob - 3 * s if on else 3 * s)
    put(canvas, kx, y1 + 3 * s, ui.shapes.circle(knob, t.ON_SOLID if on else t.MUTED), tags=(tag,))
    hover_bind(canvas, tag)
    canvas.tag_bind(tag, "<ButtonRelease-1>", lambda _e: command())


def draw_segmented(canvas: tk.Canvas, ui: t.Ui, x_right: float, cy: float,
                   options: list[tuple[object, str]], current: object, *, tag: str,
                   command: Callable[[object], None]) -> None:
    """Row of mutually exclusive choices, right-aligned at x_right."""
    s, f = ui.s, ui.fonts
    widths = [f.small.measure(label) + 20 * s for _v, label in options]
    total, h = sum(widths) + 4 * s, 28 * s
    x = x_right - total
    put(canvas, x, cy - h / 2, ui.shapes.rounded(total, h, 8 * s, t.SURFACE_2))
    x += 2 * s
    for i, ((value, label), w) in enumerate(zip(options, widths)):
        item_tag = f"{tag}{i}"
        selected = value == current
        fill = t.BRAND_SOFT if selected else t.SURFACE_2   # unselected: invisible but clickable
        put(canvas, x, cy - h / 2 + 2 * s, ui.shapes.rounded(w, h - 4 * s, 6 * s, fill), tags=(item_tag,))
        canvas.create_text(x + w / 2, cy, text=label, fill=t.BRAND if selected else t.MUTED,
                           font=f.small, tags=(item_tag,))
        hover_bind(canvas, item_tag)
        canvas.tag_bind(item_tag, "<ButtonRelease-1>", lambda _e, v=value: command(v))
        x += w


@dataclass(frozen=True)
class MenuItem:
    icon: str
    text: str
    command: Callable[[], None]
    color: str | None = None    # None = normal text color


class PopupMenu(tk.Toplevel):
    """Rounded context menu that closes on outside click or Escape."""

    def __init__(self, root: tk.Misc, ui: t.Ui, items: list[MenuItem], x: int, y: int,
                 own_focus: bool = False) -> None:
        """`own_focus`: for a menu opened while the main window is hidden; it closes when it loses focus."""
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=t.BG)
        self.items = tuple(items)
        s, fonts, shapes = ui.s, ui.fonts, ui.shapes
        row_h, pad = int(32 * s), int(6 * s)
        width = int(max(fonts.body.measure(i.text) for i in items) + 64 * s)
        height = row_h * len(items) + 2 * pad
        c = tk.Canvas(self, width=width, height=height, bg=t.BG, highlightthickness=0)
        c.pack()
        put(c, 0, 0, shapes.rounded(width, height, 10 * s, t.SURFACE_2, t.SURFACE_3, 1))
        hover = shapes.rounded(width - 2 * pad, row_h, 7 * s, t.SURFACE_3)
        plain = shapes.rounded(width - 2 * pad, row_h, 7 * s, t.SURFACE_2)   # full-row click area
        for i, item in enumerate(items):
            top = pad + i * row_h
            tag = f"row{i}"
            color = item.color or t.TEXT
            bg_id = put(c, pad, top, plain, tags=(tag,))
            hold(c, hover)
            c.create_text(pad + 14 * s, top + row_h / 2, text=item.icon, fill=color, font=fonts.icon_small, tags=(tag,))
            c.create_text(pad + 34 * s, top + row_h / 2, text=item.text, anchor="w", fill=color, font=fonts.body, tags=(tag,))
            c.tag_bind(tag, "<Enter>", lambda _e, b=bg_id: c.itemconfigure(b, image=hover))
            c.tag_bind(tag, "<Leave>", lambda _e, b=bg_id: c.itemconfigure(b, image=plain))
            c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, cmd=item.command: self._run(cmd))
        # winfo_screenwidth() is only the primary monitor; place on the monitor clicked.
        px, py = monitors.place_popup(monitors.list_monitors(), x, y, width, height,
                                      anchor_top=y - int(44 * s))
        self.geometry(f"+{px}+{py}")
        self._root_win = root
        self._binds = [
            (seq, root.bind(seq, lambda _e: self.close(), add="+"))
            for seq in ("<Button-1>", "<Escape>", "<Deactivate>", "<Unmap>")
        ]
        if own_focus:
            self.bind("<FocusOut>", lambda _e: self.close())
            self.bind("<Escape>", lambda _e: self.close())
            self.focus_force()

    def close(self) -> None:
        if not self.winfo_exists():
            return
        for sequence, funcid in self._binds:
            try:
                self._root_win.unbind(sequence, funcid)
            except tk.TclError:
                pass
        self.destroy()

    def _run(self, command: Callable[[], None]) -> None:
        self.close()
        command()


@dataclass(frozen=True)
class Field:
    label: str
    initial: str = ""
    hint: str = ""
    validate: Callable[[str], str | None] | None = None  # returns error text or None


class ConfirmDialog(tk.Toplevel):
    """Modal dialog: title, body, optional text field, Cancel + confirm."""

    def __init__(self, root: tk.Misc, ui: t.Ui, *, title: str, body: str, confirm: str,
                 on_confirm: Callable[[str], None], danger: bool = False,
                 field: Field | None = None, other: tuple[str, Callable[[], None]] | None = None) -> None:
        """`other`: a second choice (label, command) in place of Cancel; Escape still just closes."""
        super().__init__(root)
        self.withdraw()
        self.title(t.APP_NAME)
        self.configure(bg=t.BG)
        self.resizable(False, False)
        self.transient(root)
        self.ui, self.fonts, self.s, self.field, self.on_confirm = ui, ui.fonts, ui.s, field, on_confirm
        s, fonts = ui.s, ui.fonts
        width, pad = int(360 * s), 22 * s
        body_h = self._text_height(body, width - 2 * pad)
        field_h = 86 * s if field else 0
        height = int(pad + 30 * s + body_h + 20 * s + field_h + 36 * s + pad)
        c = self.canvas = tk.Canvas(self, width=width, height=height, bg=t.BG, highlightthickness=0)
        c.pack()
        c.create_text(pad, pad, text=title, anchor="nw", fill=t.TEXT, font=fonts.name)
        c.create_text(pad, pad + 30 * s, text=body, anchor="nw", width=width - 2 * pad, fill=t.MUTED, font=fonts.body)
        self.entry: tk.Entry | None = None
        self.error_id: int | None = None
        if field:
            self._build_field(pad + 30 * s + body_h + 18 * s, width, pad)
        by1, by2 = height - pad - 36 * s, height - pad
        ok_bg, ok_hover = (t.RED_SOFT, t.RED_HOVER) if danger else (t.BRAND_SOFT, t.BRAND_HOVER)
        ok_w = fonts.strong.measure(confirm) + 36 * s
        canvas_button(c, ui, (width - pad - ok_w, by1, width - pad, by2), tag="ok", label=confirm,
                      fg=t.RED if danger else t.BRAND, bg=ok_bg, hover=ok_hover, command=self._confirm)
        cancel_x2 = width - pad - ok_w - 8 * s
        canvas_button(c, ui, (cancel_x2 - 84 * s, by1, cancel_x2, by2), tag="cancel",
                      label=other[0] if other else "Cancel", fg=t.MUTED,
                      command=(lambda: self._other(other[1])) if other else self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._confirm())
        self._show(root, width)

    def _text_height(self, text: str, width: float) -> float:
        probe = tk.Canvas(self)
        item = probe.create_text(0, 0, text=text, width=width, font=self.fonts.body, anchor="nw")
        height = probe.bbox(item)[3]
        probe.destroy()
        return height

    def _build_field(self, y: float, width: int, pad: float) -> None:
        s, f, c, field = self.s, self.fonts, self.canvas, self.field
        c.create_text(pad, y, text=field.label, anchor="nw", fill=t.TEXT, font=f.strong)
        self.entry = tk.Entry(
            self, font=f.body, bg=t.SURFACE_2, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
            highlightthickness=1, highlightbackground=t.EDGE, highlightcolor=t.BRAND, bd=6,
        )
        self.entry.insert(0, field.initial)
        c.create_window(pad, y + 22 * s, window=self.entry, anchor="nw", width=width - 2 * pad, height=34 * s)
        self.error_id = c.create_text(pad, y + 64 * s, text=field.hint, anchor="nw", fill=t.FAINT, font=f.small)
        self.entry.bind("<KeyRelease>", lambda _e: self._validate())

    def _validate(self) -> str | None:
        if not self.field or not self.entry or not self.field.validate:
            return None
        error = self.field.validate(self.entry.get())
        if self.error_id is not None:
            text, color = (error, t.RED) if error else (self.field.hint, t.FAINT)
            self.canvas.itemconfigure(self.error_id, text=text, fill=color)
        return error

    def _show(self, root: tk.Misc, width: int) -> None:
        self.update_idletasks()
        height = self.winfo_reqheight() + frame_allowance(self.s)
        x, y = monitors.place_over(monitors.list_monitors(), window_rect(root), width, height, drop=int(80 * self.s))
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        t.style_titlebar(self)
        self.grab_set()
        self.focus_force()
        if self.entry:
            self.entry.focus_set()
            self.entry.select_range(0, "end")

    def _other(self, command: Callable[[], None]) -> None:
        self.grab_release()
        self.destroy()
        command()

    def _confirm(self) -> None:
        if self._validate():
            return
        value = self.entry.get().strip() if self.entry else ""
        self.grab_release()
        self.destroy()
        self.on_confirm(value)


class Toast:
    """Message pill at the bottom of the window. A message too long for one line wraps (up to
    TOAST_MAX_LINES) and stays a little longer."""

    KINDS = {"ok": (ICON_CHECK, "GREEN"), "info": (ICON_INFO, "BLUE"), "error": (ICON_WARN, "RED")}

    def __init__(self, root: tk.Misc, ui: t.Ui) -> None:
        self.root, self.ui = root, ui
        self.canvas = tk.Canvas(root, bg=t.BG, highlightthickness=0, bd=0)
        self._job: str | None = None

    def show(self, text: str, kind: str = "ok") -> None:
        s, f, c = self.ui.s, self.ui.fonts, self.canvas
        icon, token = self.KINDS.get(kind, self.KINDS["info"])
        max_text = max(60 * s, self.root.winfo_width() - 90 * s)
        lines = t.wrap(f.body, text, max_text, TOAST_MAX_LINES)
        line_h = 16 * s
        w = int(max(f.body.measure(line) for line in lines) + 52 * s)
        h = int(36 * s + line_h * (len(lines) - 1))
        reset_canvas(c)
        c.configure(width=w, height=h)
        put(c, 0, 0, self.ui.shapes.rounded(w, h, 18 * s, t.SURFACE_3, t.EDGE, 1))
        c.create_text(18 * s, 18 * s, text=icon, fill=t.color(token), font=f.icon_small)
        for index, line in enumerate(lines):
            c.create_text(32 * s, 18 * s + line_h * index, text=line, anchor="w", fill=t.TEXT, font=f.body)
        c.place(relx=0.5, rely=1.0, y=-int(14 * s), anchor="s")
        # Canvas.lift() means 'raise a canvas item' (needs a tag); raise the widget itself.
        c.tk.call("raise", c._w)
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(TOAST_MS + TOAST_LINE_MS * (len(lines) - 1), self.hide)

    def hide(self) -> None:
        self._job = None
        self.canvas.place_forget()

    def destroy(self) -> None:
        if self._job:
            self.root.after_cancel(self._job)
            self._job = None
        self.canvas.destroy()
