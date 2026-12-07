"""The window as a desktop gadget until it is clicked (mixed into the app class).

With the "List on click" setting on (and the "In use now" card shown), the
window is a gadget: just the card (plus any warning notices), filling a
frameless window with rounded corners. Drag it to move it; right-click it for a small
menu. A click opens the full window: the title bar, the FoX Usage Swap header,
the filter, the search box and the account list. Clicking outside FoX (the
window loses the focus to another program) turns it back into the gadget.

While this is on, the list keeps to one column however wide the window is (the
card grows with the window instead, see ui_now), so the window height can
always follow what is shown. It never folds while the window is docked
full-height, while a card is being dragged, or while a dialog holds the input.
"""

from __future__ import annotations

import tkinter as tk

import ui_icons as icons
import ui_theme as t
from ui_widgets import MenuItem, PopupMenu

FOCUS_CHECK_MS = 100         # after the window loses the focus, before looking where it went
DRAG_PX = 4                  # a press that moves further than this drags the gadget instead of opening it
CONTROL_TAGS = {"best", "agbest", "auto", "agauto"}    # the card's own buttons: never open or drag


class FoldListMixin:
    """Expects the app to provide: root, s, settings, wm, drag, header, summary, toolbar, body, sized_for,
    ui, win_w, _ag_available(), _fit_height(), show_window(), _hide_to_tray(), quit()."""

    list_folded = False
    fold_started = False         # folded once already: the window opens as the gadget
    fold_job: str | None = None
    gadget_press: tuple[int, int, int, int] | None = None    # pointer x, y and window x, y at the press
    gadget_moved = False

    def _bind_fold(self) -> None:
        """Once per run: the root's bindings reach every widget inside the main window."""
        r = self.root
        r.bind("<ButtonPress-1>", self._on_gadget_press, add="+")
        r.bind("<B1-Motion>", self._on_gadget_motion, add="+")
        r.bind("<ButtonRelease-1>", self._on_gadget_release, add="+")
        r.bind("<ButtonRelease-3>", self._on_gadget_menu, add="+")
        r.bind("<FocusOut>", self._on_focus_out, add="+")

    def _fold_enabled(self) -> bool:
        return bool(self.settings.fold_list) and self._ag_available() and self.wm.docked is None

    # ----- the gadget: click, drag, menu -----
    def _on_control(self, event: tk.Event) -> bool:
        """The press is on one of the card's buttons (Next, auto-switch)."""
        if getattr(event, "widget", None) is not self.summary:
            return False
        return bool(CONTROL_TAGS & set(self.summary.gettags("current")))

    def _on_gadget_press(self, event: tk.Event) -> None:
        if not self.list_folded or self._on_control(event):
            self.gadget_press = None
            return
        self.gadget_press = (event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y())
        self.gadget_moved = False

    def _on_gadget_motion(self, event: tk.Event) -> None:
        if self.gadget_press is None or not self.list_folded:
            return
        px, py, wx, wy = self.gadget_press
        dx, dy = event.x_root - px, event.y_root - py
        if not self.gadget_moved and abs(dx) + abs(dy) <= DRAG_PX:
            return
        self.gadget_moved = True
        self.root.geometry(f"+{wx + dx}+{wy + dy}")

    def _on_gadget_release(self, _event: tk.Event) -> None:
        pressed, moved = self.gadget_press, self.gadget_moved
        self.gadget_press, self.gadget_moved = None, False
        if pressed is not None and not moved and self.list_folded:
            self._open_full()

    def _on_gadget_menu(self, event: tk.Event) -> None:
        if not self.list_folded:
            return
        PopupMenu(self.root, self.ui, [
            MenuItem(icons.MONITOR, f"Open {t.APP_NAME}", self._open_full),
            MenuItem(icons.MINUS_CIRCLE, "Hide to the tray",
                     lambda: self._hide_to_tray(hint=False)),
            MenuItem(icons.CLOSE, "Quit", self.quit, t.RED),
        ], event.x_root, event.y_root)

    def _open_full(self) -> None:
        self._cancel_fold()
        if self.list_folded:
            self._unfold_list()
        try:
            self.root.focus_force()         # so a click in another program folds it again
        except tk.TclError:
            pass

    # ----- folding back when FoX loses the focus -----
    def _on_focus_out(self, _event: tk.Event) -> None:
        if self._fold_enabled() and not self.list_folded:
            self._schedule_fold()

    def _schedule_fold(self) -> None:
        self._cancel_fold()
        self.fold_job = self.root.after(FOCUS_CHECK_MS, self._fold_if_away)

    def _cancel_fold(self) -> None:
        if self.fold_job is not None:
            self.root.after_cancel(self.fold_job)
            self.fold_job = None

    def _fold_if_away(self) -> None:
        self.fold_job = None
        if not self._fold_enabled() or self.list_folded or self._app_has_focus():
            return                          # focus moved inside FoX: a later FocusOut looks again
        if self._list_in_use():
            self._schedule_fold()           # look again once the drag or dialog is over
            return
        self._fold_list()

    def _list_in_use(self) -> bool:
        return self.drag is not None or self.root.grab_current() is not None

    def _app_has_focus(self) -> bool:
        """The keyboard focus is in the main window or one of FoX's menus and windows."""
        try:
            return self.root.focus_get() is not None
        except (tk.TclError, KeyError):     # focus in a widget tkinter does not know
            return False

    # ----- switching between the gadget and the full window -----
    def _fold_list(self) -> None:
        self.list_folded = True
        self.fold_started = True
        for widget in (self.header, self.toolbar, self.body):
            widget.pack_forget()
        self._gadget_colors(True)
        self.root.minsize(self.win_w, 1)
        self._set_frameless(True)
        self._redraw_card()
        self._refit()

    def _unfold_list(self) -> None:
        self.list_folded = False
        self._gadget_colors(False)
        self.header.pack(fill="x", before=self.summary)
        self.toolbar.pack(fill="x")
        self.body.pack(fill="both", expand=True)
        self.root.minsize(self.win_w, int(260 * self.s))
        self._set_frameless(False)
        self._redraw_card()
        self._refit()

    def _set_frameless(self, on: bool) -> None:
        """No title bar or borders for the gadget; Windows 11 still rounds its corners."""
        r = self.root
        try:
            if bool(r.overrideredirect()) == on:
                return
            shown = r.state() == "normal"
            if shown:
                r.withdraw()                # Windows applies the change when the window is shown again
            r.overrideredirect(on)
            if shown:
                r.deiconify()
            t.style_titlebar(r)             # dark caption and rounded corners, framed or not
        except tk.TclError:
            pass

    def _redraw_card(self) -> None:
        self.chrome_keys.pop("summary", None)
        self.chrome_keys.pop("header", None)
        self._draw_summary()

    def _gadget_colors(self, on: bool) -> None:
        """The gadget is the card itself: no dark border, the window's rounded corners are the card's."""
        bg = t.SURFACE_2 if on else t.BG
        self.root.configure(bg=bg)
        self.summary.configure(bg=bg)

    def _card_margin(self) -> int:
        """Space left and right of the card: none in the gadget, where the card fills the window."""
        return 0 if self.list_folded else self.margin

    def _refit(self) -> None:
        self.sized_for = None
        self._fit_height()

    def _sync_fold(self) -> None:
        """After a render: the first time, turn into the gadget; later, when FoX lost the focus.
        Back to the full window when the setting no longer allows the gadget."""
        if not self._fold_enabled():
            self._cancel_fold()
            if self.list_folded:
                self._unfold_list()
            return
        if self.list_folded or self.fold_job is not None or self._list_in_use():
            return
        if not self.fold_started or not self._app_has_focus():
            self._fold_list()
