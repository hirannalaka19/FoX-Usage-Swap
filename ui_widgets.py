"""Small dark widgets drawn on canvases: buttons, popup menu, dialog, toast."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import monitors
import ui_theme as t
from ui_shapes import Shapes

TOAST_MS = 2600

ICON_CHECK = ""
ICON_INFO = ""
ICON_WARN = ""


@dataclass(frozen=True)
class ButtonItems:
    bg: int
    icon: int | None
    label: int | None


def canvas_button(
    canvas: tk.Canvas, shapes: Shapes, fonts: t.Fonts, box: tuple[float, float, float, float],
    *, tag: str, command: Callable[[], None], label: str | None = None, icon: str | None = None,
    fg: str = t.TEXT, bg: str = t.SURFACE_2, hover: str = t.SURFACE_3, radius: float = 8,
    font=None,
) -> ButtonItems:
    """Rounded button on a canvas with hover state. Returns its item ids."""
    x1, y1, x2, y2 = box
    normal_img = shapes.rounded(x2 - x1, y2 - y1, radius, bg)
    hover_img = shapes.rounded(x2 - x1, y2 - y1, radius, hover)
    bg_id = canvas.create_image(x1, y1, image=normal_img, anchor="nw", tags=(tag,))
    font = font or fonts.strong
    cy = (y1 + y2) / 2
    icon_w = fonts.icon_small.measure(icon) if icon else 0
    label_w = font.measure(label) if label else 0
    gap = 6 if icon and label else 0
    x = (x1 + x2 - icon_w - gap - label_w) / 2
    icon_id = label_id = None
    if icon:
        icon_id = canvas.create_text(x, cy, text=icon, anchor="w", fill=fg, font=fonts.icon_small, tags=(tag,))
    if label:
        label_id = canvas.create_text(x + icon_w + gap, cy, text=label, anchor="w", fill=fg, font=font, tags=(tag,))

    def enter(_e: tk.Event) -> None:
        canvas.itemconfigure(bg_id, image=hover_img)
        canvas.configure(cursor="hand2")

    def leave(_e: tk.Event) -> None:
        canvas.itemconfigure(bg_id, image=normal_img)
        canvas.configure(cursor="")

    canvas.tag_bind(tag, "<Enter>", enter)
    canvas.tag_bind(tag, "<Leave>", leave)
    canvas.tag_bind(tag, "<ButtonRelease-1>", lambda _e: command())
    return ButtonItems(bg=bg_id, icon=icon_id, label=label_id)


@dataclass(frozen=True)
class MenuItem:
    icon: str
    text: str
    command: Callable[[], None]
    color: str = t.TEXT


class PopupMenu(tk.Toplevel):
    """Dark rounded context menu that closes on outside click or Escape."""

    def __init__(self, root: tk.Tk, shapes: Shapes, fonts: t.Fonts, scale: float,
                 items: list[MenuItem], x: int, y: int) -> None:
        super().__init__(root)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=t.BG)
        s = scale
        row_h, pad = int(32 * s), int(6 * s)
        width = int(max(fonts.body.measure(i.text) for i in items) + 64 * s)
        height = row_h * len(items) + 2 * pad
        c = tk.Canvas(self, width=width, height=height, bg=t.BG, highlightthickness=0)
        c.pack()
        c.create_image(0, 0, image=shapes.rounded(width, height, 10 * s, t.SURFACE_2, t.SURFACE_3, 1), anchor="nw")
        hover = shapes.rounded(width - 2 * pad, row_h, 7 * s, t.SURFACE_3)
        for i, item in enumerate(items):
            top = pad + i * row_h
            tag = f"row{i}"
            bg_id = c.create_image(pad, top, image=hover, anchor="nw", state="hidden", tags=(tag,))
            c.create_text(pad + 14 * s, top + row_h / 2, text=item.icon, fill=item.color, font=fonts.icon_small, tags=(tag,))
            c.create_text(pad + 34 * s, top + row_h / 2, text=item.text, anchor="w", fill=item.color, font=fonts.body, tags=(tag,))
            c.tag_bind(tag, "<Enter>", lambda _e, b=bg_id: c.itemconfigure(b, state="normal"))
            c.tag_bind(tag, "<Leave>", lambda _e, b=bg_id: c.itemconfigure(b, state="hidden"))
            c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, cmd=item.command: self._run(cmd))
        # winfo_screenwidth() is only the primary monitor; place on the monitor clicked.
        px, py = monitors.place_popup(monitors.list_monitors(), x, y, width, height,
                                      anchor_top=y - int(44 * s))
        self.geometry(f"+{px}+{py}")
        self._root = root
        self._binds = [
            ("<Button-1>", root.bind("<Button-1>", lambda _e: self.close(), add="+")),
            ("<Escape>", root.bind("<Escape>", lambda _e: self.close(), add="+")),
            ("<Deactivate>", root.bind("<Deactivate>", lambda _e: self.close(), add="+")),
            ("<Unmap>", root.bind("<Unmap>", lambda _e: self.close(), add="+")),
        ]

    def close(self) -> None:
        if not self.winfo_exists():
            return
        for sequence, funcid in self._binds:
            try:
                self._root.unbind(sequence, funcid)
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
    """Modal dark dialog: title, body, optional text field, Cancel + confirm."""

    def __init__(self, root: tk.Tk, shapes: Shapes, fonts: t.Fonts, scale: float, *,
                 title: str, body: str, confirm: str, on_confirm: Callable[[str], None],
                 danger: bool = False, field: Field | None = None) -> None:
        super().__init__(root)
        self.withdraw()
        self.title(t.APP_NAME)
        self.configure(bg=t.BG)
        self.resizable(False, False)
        self.transient(root)
        self.fonts, self.s, self.field, self.on_confirm = fonts, scale, field, on_confirm
        s = scale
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
        canvas_button(c, shapes, fonts, (width - pad - ok_w, by1, width - pad, by2), tag="ok",
                      label=confirm, fg=t.RED if danger else t.BRAND, bg=ok_bg, hover=ok_hover,
                      radius=8 * s, command=self._confirm)
        cancel_x2 = width - pad - ok_w - 8 * s
        canvas_button(c, shapes, fonts, (cancel_x2 - 84 * s, by1, cancel_x2, by2), tag="cancel",
                      label="Cancel", fg=t.MUTED, radius=8 * s, command=self.destroy)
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
        self.entry.bind("<KeyRelease>", lambda _e: self._validate(show_hint=True))

    def _validate(self, show_hint: bool = False) -> str | None:
        if not self.field or not self.entry or not self.field.validate:
            return None
        error = self.field.validate(self.entry.get())
        if self.error_id is not None:
            text, color = (error, t.RED) if error else (self.field.hint, t.FAINT)
            self.canvas.itemconfigure(self.error_id, text=text if (error or show_hint) else self.field.hint, fill=color)
        return error

    def _show(self, root: tk.Tk, width: int) -> None:
        root.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - width) // 2
        y = root.winfo_rooty() + int(80 * self.s)
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        t.style_titlebar(self)
        self.grab_set()
        self.focus_force()
        if self.entry:
            self.entry.focus_set()
            self.entry.select_range(0, "end")

    def _confirm(self) -> None:
        if self._validate():
            return
        value = self.entry.get().strip() if self.entry else ""
        self.grab_release()
        self.destroy()
        self.on_confirm(value)


class Toast:
    """Short message pill at the bottom of the window."""

    KINDS = {"ok": (ICON_CHECK, t.GREEN), "info": (ICON_INFO, t.BLUE), "error": (ICON_WARN, t.RED)}

    def __init__(self, root: tk.Tk, shapes: Shapes, fonts: t.Fonts, scale: float) -> None:
        self.root, self.shapes, self.fonts, self.s = root, shapes, fonts, scale
        self.canvas = tk.Canvas(root, bg=t.BG, highlightthickness=0, bd=0)
        self._job: str | None = None

    def show(self, text: str, kind: str = "ok") -> None:
        s, f, c = self.s, self.fonts, self.canvas
        icon, color = self.KINDS.get(kind, self.KINDS["info"])
        max_text = self.root.winfo_width() - 90 * s
        text = t.ellipsize(f.body, text, max_text)
        w = int(f.body.measure(text) + 52 * s)
        h = int(36 * s)
        c.delete("all")
        c.configure(width=w, height=h)
        c.create_image(0, 0, image=self.shapes.rounded(w, h, h / 2, t.SURFACE_3, t.EDGE, 1), anchor="nw")
        c.create_text(18 * s, h / 2, text=icon, fill=color, font=f.icon_small)
        c.create_text(32 * s, h / 2, text=text, anchor="w", fill=t.TEXT, font=f.body)
        c.place(relx=0.5, rely=1.0, y=-int(14 * s), anchor="s")
        # Canvas.lift() means 'raise a canvas item' (needs a tag); raise the widget itself.
        c.tk.call("raise", c._w)
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(TOAST_MS, self.hide)

    def hide(self) -> None:
        self._job = None
        self.canvas.place_forget()
