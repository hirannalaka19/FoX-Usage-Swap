"""The account list of the main window (mixed into the app class).

Toolbar (search, sort, compact, show all), which accounts are visible, the
grid layout, drag to reorder and the keyboard shortcuts.

Two views: "focus" shows only the account Claude Code is using, with an
overview bar of the others; "all" shows every account.
"""

from __future__ import annotations

import tkinter as tk
from datetime import datetime, timezone

import ui_theme as t
import view
from cswap_data import Account, effective_pct
from ui_overview import OverviewCard, OverviewItem, OverviewView, Skeleton
from ui_shapes import put
from ui_widgets import MenuItem, PopupMenu, canvas_button, reset_canvas

SEARCH_DELAY_MS = 160
TOOLBAR_H = 46                   # search, sort and view buttons; the provider filter adds its own row
SEARCH_HINT = "Search accounts"
MAX_KEY_ACCOUNTS = 9

ICON_ADD = ""
ICON_SEARCH = ""
ICON_SORT = ""
ICON_LIST = ""
ICON_ONE = ""
ICON_ALL = ""


class ListMixin:
    """Expects the app to provide: root, ui, s, fonts, shapes, settings, snapshot, toolbar, body,
    inner, inner_id, rows, shown, margin, gap, card_w, wm, apply_setting(), _render(), _changed()."""

    # ----- toolbar: search, sort, compact, show all -----
    def _build_search(self) -> None:
        self.search_entry = tk.Entry(
            self.toolbar, font=self.fonts.body, bg=t.SURFACE_2, fg=t.FAINT, insertbackground=t.TEXT,
            relief="flat", highlightthickness=0, bd=0,
        )
        self.search_hint = not self.query
        self.search_entry.insert(0, self.query or SEARCH_HINT)
        if self.query:
            self.search_entry.configure(fg=t.TEXT)
        self.search_entry.bind("<FocusIn>", self._search_focus_in)
        self.search_entry.bind("<FocusOut>", self._search_focus_out)
        self.search_entry.bind("<KeyRelease>", self._search_changed)
        self.search_entry.bind("<Escape>", self._search_clear)

    def _search_focus_in(self, _e: tk.Event) -> None:
        if self.search_hint:
            self.search_hint = False
            self.search_entry.delete(0, "end")
            self.search_entry.configure(fg=t.TEXT)

    def _search_focus_out(self, _e: tk.Event) -> None:
        if not self.search_entry.get():
            self.search_hint = True
            self.search_entry.insert(0, SEARCH_HINT)
            self.search_entry.configure(fg=t.FAINT)

    def _search_changed(self, _e: tk.Event) -> None:
        if self.search_job is not None:
            self.root.after_cancel(self.search_job)
        self.search_job = self.root.after(SEARCH_DELAY_MS, self._apply_search)

    def _apply_search(self) -> None:
        self.search_job = None
        query = "" if self.search_hint else self.search_entry.get().strip()
        if query != self.query:
            self.query = query
            self._render()

    def _search_clear(self, _e: tk.Event) -> None:
        self.search_entry.delete(0, "end")
        self.root.focus_set()
        self._apply_search()

    def _draw_toolbar(self) -> None:
        showing_all = self.settings.view == "all"
        if not self._changed("toolbar", (self.settings.sort, self.settings.compact, showing_all,
                                         self._ag_available(), self.settings.provider)):
            return
        c, s, f = self.toolbar, self.s, self.fonts
        reset_canvas(c)
        h = 34 * s
        right = self._view_width() - self.margin
        top = self._draw_provider_filter(c, 0, right)        # All / Claude / Antigravity, when both exist
        c.configure(height=int(TOOLBAR_H * s + top))
        compact = self.settings.compact
        toggles = [
            ("compact", ICON_LIST, compact, "Show full cards" if compact else "Compact list",
             lambda: self.apply_setting("compact", not compact)),
            ("viewmode", ICON_ALL if showing_all else ICON_ONE, showing_all,
             "Show only the account in use (Ctrl+L)" if showing_all else "Show all accounts (Ctrl+L)",
             self._toggle_view),
        ]
        for tag, icon, on, tip, command in toggles:
            canvas_button(c, self.ui, (right - h, top, right, top + h), tag=tag, icon=icon,
                          fg=t.BRAND if on else t.MUTED, bg=t.BRAND_SOFT if on else t.SURFACE_2,
                          hover=t.BRAND_HOVER if on else t.SURFACE_3, tip=tip, command=command)
            right -= h + 6 * s
        label = view.SORT_LABELS[self.settings.sort]
        sw = f.small.measure(label) + 40 * s
        sort_x = right - sw
        canvas_button(c, self.ui, (sort_x, top, right, top + h), tag="sort", label=label, icon=ICON_SORT,
                      fg=t.MUTED, font=f.small, tip="Sort accounts",
                      command=lambda: self._open_sort_menu(sort_x, top))
        right -= sw + 6 * s
        put(c, self.margin, top, self.shapes.rounded(right - self.margin, h, 9 * s, t.SURFACE_2))
        c.create_text(self.margin + 16 * s, top + h / 2, text=ICON_SEARCH, fill=t.FAINT, font=f.icon_small)
        c.create_window(self.margin + 30 * s, top + h / 2, window=self.search_entry, anchor="w",
                        width=max(20, right - self.margin - 40 * s), height=22 * s)

    def _open_sort_menu(self, x: float, top: float = 0) -> None:
        items = [
            MenuItem(ICON_SORT, label, lambda m=mode: self.apply_setting("sort", m),
                     t.BRAND if mode == self.settings.sort else None)
            for mode, label in view.SORT_LABELS.items()
        ]
        PopupMenu(self.root, self.ui, items, self.toolbar.winfo_rootx() + int(x),
                  self.toolbar.winfo_rooty() + int(top + 38 * self.s))

    # ----- which accounts are shown -----
    def _focus_mode(self) -> bool:
        """Only the account in use is shown: the default view, unless searching."""
        return self.settings.view == "focus" and self._has_overview()

    def _visible_accounts(self, now: datetime) -> list[Account]:
        if self._focus_mode():
            return [self._active_account()]
        found = view.filter_accounts(self._accounts(), self.query)
        ordered = view.sort_accounts(found, self.settings.sort, self.settings.order, now)
        if self._has_overview():        # the account in use stays on top, above the "show all" bar
            ordered.sort(key=lambda a: not a.active)
        return ordered

    def _has_overview(self) -> bool:
        return (len(self._accounts()) > 1 and not self.query and self._active_account() is not None
                and self._shows_claude())

    def _toggle_view(self) -> None:
        self.apply_setting("view", "focus" if self.settings.view == "all" else "all")
        self.body.yview_moveto(0)

    def _overview_view(self, now: datetime) -> OverviewView:
        items = []
        for acct in self._ordered_accounts():
            trusted = acct.status == "ok" and not acct.stale and acct.windows
            used = max(effective_pct(w, now) for w in acct.windows) if trusted else None
            items.append(OverviewItem(acct.number, acct.name, used, acct.active))
        return OverviewView(self.card_w, tuple(items), self.settings.view == "all")

    def _pick_from_overview(self, number: int) -> None:
        acct = self._account_by_number(number)
        if acct is not None:
            self._ask_switch(acct)

    # ----- body layout -----
    def _build_list_widgets(self) -> None:
        self.drop_line = tk.Frame(self.inner, bg=t.BRAND)
        self.message = tk.Canvas(self.inner, bg=t.BG, highlightthickness=0)
        self.add_button = self._make_add_button()
        self.overview = OverviewCard(self.inner, self.ui, self._toggle_view, self._pick_from_overview)
        self.skeleton = Skeleton(self.inner, self.ui, self.card_w)

    def _update_scrollregion(self) -> None:
        bbox = self.body.bbox("all")
        if bbox:
            self.body.configure(scrollregion=(0, 0, bbox[2], bbox[3] + int(8 * self.s)))

    def _on_body_resize(self, event: tk.Event) -> None:
        columns = 1 if self._fold_enabled() else \
            max(1, (event.width - 2 * self.margin + self.gap) // (self.card_w + self.gap))
        self._draw_chrome()
        if columns != self.columns:
            self.columns = columns
            self._render()
        else:
            self._center_cards()

    def _center_cards(self) -> None:
        used = max(1, min(self.columns, self.cell_count))
        content = used * self.card_w + (used - 1) * self.gap
        x = max(self.margin, (self.body.winfo_width() - content) // 2)
        self.body.coords(self.inner_id, x, int(6 * self.s))

    def _on_wheel(self, event: tk.Event) -> None:
        if event.widget.winfo_toplevel() is not self.root:
            return                      # the wheel belongs to another window (settings, a dialog)
        if self.inner.winfo_height() > self.body.winfo_height():
            self.body.yview_scroll(int(-event.delta / 120), "units")

    def _make_add_button(self) -> tk.Canvas:
        h = int(46 * self.s)
        c = tk.Canvas(self.inner, width=self.card_w, height=h, bg=t.BG, highlightthickness=0)
        c.label = None
        return c

    def _label_add_button(self) -> None:
        """'Add account', or 'Add Claude account' / 'Add Gemini account' when the list shows one kind."""
        kind = {"claude": "Claude ", "gemini": "Gemini "}.get(self.settings.provider, "") if self._ag_available() else ""
        label = f"Add {kind}account"
        c = self.add_button
        if c.label == label:
            return
        c.label = label
        reset_canvas(c)
        canvas_button(c, self.ui, (0, 0, self.card_w, int(46 * self.s)), tag="add", label=label, icon=ICON_ADD,
                      fg=t.MUTED, bg=t.SURFACE, hover=t.SURFACE_2, radius=14 * self.s, command=self._ask_add_account)

    def _draw_message(self, title: str, detail: str) -> None:
        c, s, f = self.message, self.s, self.fonts
        h = int(90 * s)
        reset_canvas(c)
        c.configure(width=self.card_w, height=h)
        put(c, 0, 0, self.shapes.rounded(self.card_w, h, 16 * s, t.SURFACE, t.EDGE, s))
        c.create_text(18 * s, 28 * s, text=title, anchor="w", fill=t.TEXT, font=f.name)
        c.create_text(18 * s, 58 * s, text=detail, anchor="w", fill=t.MUTED, font=f.small, width=self.card_w - 36 * s)

    def _cells(self) -> list[tk.Widget]:
        """Widgets of the list, in order."""
        cells: list[tk.Widget] = [self.rows[a.number] for a in self.shown]
        ag_cells = self._ag_cells()
        accounts = self._accounts()
        if not self.shown and not self.ag_shown and self.query:
            self._draw_message("No match", f"No account matches “{self.query}”. Press Esc to clear the search.")
            cells.append(self.message)
        elif not self.shown and not self.query and self._shows_claude() and not accounts and not ag_cells:
            self._draw_message("No accounts yet", "Press + to add your first Claude account.")
            cells.append(self.message)
        # Both accounts in use lead the list: Claude's, then Gemini's, then the overview and the rest.
        top = 1 if self.shown and self.shown[0].active else 0
        gemini = self._ag_in_use_cell()
        if gemini is not None:
            ag_cells.remove(gemini)
            cells.insert(top, gemini)
            top += 1
        if self._has_overview():
            self.overview.show(self._overview_view(datetime.now(timezone.utc)))
            cells.insert(top, self.overview)
        cells += ag_cells
        if not self._focus_mode():
            self._label_add_button()
            cells.append(self.add_button)
        return cells

    def _layout(self, kind: str) -> None:
        """Place widgets in the grid; only re-grid when order, columns or style changed."""
        cells = self._cells()
        key = (tuple(str(w) for w in cells), self.columns, kind, self.query if not self.shown else "")
        if key != self.layout_key:
            self.layout_key = key
            self.cell_count = len(cells)
            for child in self.inner.grid_slaves():
                child.grid_forget()
            for i, widget in enumerate(cells):
                row, col = divmod(i, self.columns)
                widget.grid(row=row, column=col, sticky="n", padx=(0 if col == 0 else self.gap, 0), pady=(0, self.gap))
        self._center_cards()
        self._fit_height()
        self.root.update_idletasks()
        self._update_scrollregion()

    def _show_skeleton(self) -> None:
        """First load: a placeholder card instead of an empty window."""
        for child in self.inner.grid_slaves():
            child.grid_forget()
        self.skeleton.grid(row=0, column=0, pady=(0, self.gap))
        self.layout_key, self.cell_count = None, 1
        self._center_cards()

    def _fit_height(self) -> None:
        """Fit the window to its content whenever the content's height changes."""
        if self.columns > 1:
            return
        self.root.update_idletasks()
        folded = self.list_folded            # the gadget: only the card until it is clicked (app_fold)
        bars = (self.summary,) if folded else (self.header, self.summary, self.toolbar)
        chrome = sum(w.winfo_reqheight() for w in bars)
        if self.notice.winfo_manager():
            chrome += self.notice.winfo_reqheight()
        content = 0 if folded else self.inner.winfo_reqheight() + int(14 * self.s)
        wanted = content + chrome + (0 if folded else int(8 * self.s))     # the card has its own bottom pad
        if wanted != self.sized_for:
            self.sized_for = wanted
            self.wm.set_height(wanted)

    # ----- keyboard -----
    def _bind_keys(self) -> None:
        r = self.root
        r.bind("<F5>", lambda _e: self.refresh())
        r.bind("<Control-t>", lambda _e: self.toggle_pin())
        r.bind("<Control-f>", lambda _e: self._focus_search())
        r.bind("<Control-l>", lambda _e: self._toggle_view())
        r.bind("<Control-b>", lambda _e: self._switch_to_best())
        for n in range(1, MAX_KEY_ACCOUNTS + 1):
            r.bind(f"<Control-Key-{n}>", lambda _e, index=n - 1: self._switch_by_index(index))

    def _focus_search(self) -> None:
        if self.list_folded:
            self._unfold_list()
        self.search_entry.focus_set()

    def _switch_by_index(self, index: int) -> None:
        """Ctrl+1..9: switch to that account in your own order."""
        ordered = self._ordered_accounts()
        if index < len(ordered):
            self._ask_switch(ordered[index])

    # ----- drag to reorder -----
    def _drag_start(self, acct: Account, _event: tk.Event) -> None:
        self.drag = {"account": acct, "moved": False}
        self.tooltips.hide()

    def _drop_slot(self, event: tk.Event) -> int:
        """Index in self.shown where the dragged account would be inserted."""
        widgets = [self.rows[a.number] for a in self.shown if a.number in self.rows]
        if not widgets:
            return 0
        if self.columns == 1:
            centers = [w.winfo_rooty() + w.winfo_height() / 2 for w in widgets]
            return view.drop_index(centers, event.y_root)

        def distance(w: tk.Widget) -> float:
            cx, cy = w.winfo_rootx() + w.winfo_width() / 2, w.winfo_rooty() + w.winfo_height() / 2
            return (event.x_root - cx) ** 2 + (event.y_root - cy) ** 2

        nearest = min(range(len(widgets)), key=lambda i: distance(widgets[i]))
        w = widgets[nearest]
        return nearest + (1 if event.x_root > w.winfo_rootx() + w.winfo_width() / 2 else 0)

    def _drag_move(self, event: tk.Event) -> None:
        if self.drag is None or len(self.shown) < 2:
            return
        self.drag["moved"] = True
        widgets = [self.rows[a.number] for a in self.shown if a.number in self.rows]
        slot = self._drop_slot(event)
        thick, half_gap = max(3, int(3 * self.s)), self.gap // 2
        after_last = slot >= len(widgets)
        target = widgets[-1] if after_last else widgets[slot]
        if self.columns == 1:
            y = target.winfo_y() + (target.winfo_height() + half_gap if after_last else -half_gap) - thick // 2
            self.drop_line.place(x=target.winfo_x(), y=max(0, y), width=self.card_w, height=thick)
        else:
            x = target.winfo_x() + (target.winfo_width() + half_gap if after_last else -half_gap) - thick // 2
            self.drop_line.place(x=max(0, x), y=target.winfo_y(), width=thick, height=target.winfo_height())
        self.drop_line.lift()

    def _drag_end(self, event: tk.Event) -> None:
        drag, self.drag = self.drag, None
        self.drop_line.place_forget()
        if drag is None or not drag["moved"]:
            return
        moved: Account = drag["account"]
        slot = self._drop_slot(event)
        before = self.shown[slot] if slot < len(self.shown) else None
        now = datetime.now(timezone.utc)
        current = [a.email for a in view.sort_accounts(list(self._accounts()), self.settings.sort,
                                                       self.settings.order, now)]
        order = view.move_before(current, moved.email, before.email if before else None)
        if order != tuple(e.lower() for e in current) or self.settings.sort != "custom":
            self.settings = self.settings.with_changes(order=order, sort="custom")
            self._save_settings()
        self._render()
