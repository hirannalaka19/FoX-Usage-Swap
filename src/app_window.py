"""Main window of FoX Usage Swap: chrome, notices, data refresh and rendering.

Cards are kept between refreshes and only redrawn when their content changes.
Slow work (cswap calls, downloads) runs on worker threads and reports back
through `self.results`, so Tk is only touched from the main thread.

The class is assembled from mixins: the account list (app_list), user actions
(app_actions), Windows integration (app_system), the bubble / taskbar strip /
taskbar (app_surfaces) and updates (app_updates).
"""

from __future__ import annotations

import gc
import queue
import subprocess
import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageTk

import app_settings as cfg
import error_log
import ui_icons as icons
import ui_theme as t
import antigravity_data
import auto_rule
from app_actions import ActionsMixin
from app_antigravity import AntigravityMixin
from app_fold import FoldListMixin
from app_list import TOOLBAR_H, ListMixin
from app_surfaces import SurfacesMixin
from app_system import SystemMixin
from app_updates import UpdatesMixin
from cswap_data import Account, CswapError, Snapshot, describe_problem, load_snapshot, recommend
from cswap_profile import enrich
from cswap_version import MIN_VERSION, TOOL_NAME, UPGRADE_HINT
from history import GRAPH_DAYS, History
from resources import resource_path
from self_update import Release
from system_integration import SingleInstance
from ui_card import AccountCard, CardActions, CardView, RedrawCanvas
from ui_compact import CompactRow
from ui_details import DetailActions
from ui_logos import draw_logo
from ui_shapes import Shapes, put
from ui_widgets import Toast, Tooltips, canvas_button, hover_bind, reset_canvas
from window_manager import Geometry, WindowManager

REFRESH_VISIBLE_MS = 60_000
REFRESH_HIDDEN_MS = 300_000      # in the tray: check five times less often
TICK_MS = 30_000
GC_MS = 10_000                   # cycle collection on the Tk thread, when automatic collection is off
POLL_MS = 150
CARD_WIDTH = 372
MARGIN = 14
CARD_GAP = 12
HEADER_H = 64
SUMMARY_H = 58
NOTICE_ROW_H = 44
DEFAULT_HEIGHT = 640
HEADER_BUTTON = 30
GRAPH_POINTS = 28                # points in a card's 7-day graph (four a day)

ICON_REFRESH = ""
ICON_PIN = ""
ICON_PINNED = ""
ICON_ADD = ""
ICON_SETTINGS = ""
ICON_WARN = ""
ICON_INFO = ""


@dataclass(frozen=True)
class Services:
    """What the window depends on from outside; tests swap these for fakes."""
    load: Callable[[], Snapshot]
    settings_path: Path | None = None
    history_path: Path | None = None
    tray: bool = True
    system_features: bool = True          # hotkeys, registry, taskbar, Windows notifications
    single_instance: SingleInstance | None = None
    leave: Callable[[], None] | None = None     # ends the process on quit; None: destroy the window
    start_hidden: bool = False
    versions: Callable[[], str | None] | None = None   # `cswap --version`; None: not read
    app_release: Callable[[], Release | None] | None = None                   # None: no app update checks
    app_download: Callable[[Release, Callable[[int, int], None]], Path] | None = None
    app_swap: Callable[[Path], object] | None = None                          # None: cannot replace itself
    load_antigravity: Callable[[], object] | None = None                      # None: no Antigravity accounts


@dataclass(frozen=True)
class Notice:
    severity: str                 # "warn" | "info"
    text: str
    action: str | None = None
    command: Callable[[], None] | None = None


def default_load() -> Snapshot:
    return enrich(load_snapshot())


class FoxUsageSwapApp(ListMixin, ActionsMixin, SystemMixin, SurfacesMixin, UpdatesMixin, AntigravityMixin,
                      FoldListMixin):
    def __init__(self, root: tk.Tk, services: Services | None = None) -> None:
        self.root = root
        self.services = services or Services(load=default_load, load_antigravity=antigravity_data.Loader())
        self.settings = cfg.load(self.services.settings_path)
        self.dpi = root.winfo_fpixels("1i") / 96.0
        self.results: queue.Queue[tuple[str, object]] = queue.Queue()
        self.tray_commands: queue.Queue[tuple] = queue.Queue()
        self.history = History(self.services.history_path)
        self.snapshot: Snapshot | None = None
        self.antigravity = None                     # AgState once read; None: Antigravity not installed
        self.ag_shown = []
        self.loading = False
        self.closing = False
        self.pinned = self.settings.pinned
        self.status = "Loading…"
        self.query = ""
        self.columns = 1
        self.cell_count = 1
        self.rows: dict[int | str, RedrawCanvas] = {}     # Claude: slot number; Gemini: "ag:<email>"
        self.shown: list[Account] = []
        self.layout_key: tuple | None = None
        self.sized_for: int | None = None
        self.drag: dict | None = None
        self.login_proc: subprocess.Popen | None = None
        self.login_queue: list[Account] = []
        self.refresh_job: str | None = None
        self.save_job: str | None = None
        self.search_job: str | None = None
        self.refresh_pending = False
        self.switching = False
        self.last_switch_at: datetime | None = None
        self.expected_active: int | None = None     # account this app is switching to
        self.settings_dialog = None
        self._apply_look()
        self._build()
        error_log.install(root, lambda msg: self.toast.show(msg, "error"))
        self.wm = WindowManager(root, self.s, self._on_normal_geometry)
        self.wm.place_initial(self.win_w, self.settings.height or int(DEFAULT_HEIGHT * self.s),
                              self.settings.x, self.settings.y)
        self._bind_fold()
        root.bind("<Configure>", self._on_window_resize, add="+")
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.attributes("-topmost", self.pinned)
        self._start_system()
        self._start_surfaces()
        self._start_updates()
        self.refresh()
        root.after(POLL_MS, self._poll)
        root.after(TICK_MS, self._tick)
        root.after(GC_MS, self._collect_garbage)

    # ----- look (theme + size) -----
    def _apply_look(self) -> None:
        t.set_theme(self.settings.theme)
        self.s = self.dpi * float(self.settings.zoom)
        self.fonts = t.load_fonts(self.root, float(self.settings.zoom))
        self.shapes = Shapes(self.root)
        self.ui = t.Ui(self.shapes, self.fonts, self.s)
        self.card_w = int(CARD_WIDTH * self.s)
        self.margin = int(MARGIN * self.s)
        self.gap = int(CARD_GAP * self.s)
        self.win_w = self.card_w + 2 * self.margin
        self.logo = self._load_logo()
        self.chrome_keys: dict[str, tuple] = {}
        self.card_uis: dict[float, t.Ui] = {}      # the "In use now" card's look per size (app_antigravity)

    def _load_logo(self) -> ImageTk.PhotoImage | None:
        path = resource_path("logo.png")
        if not path.exists():
            return None
        size = int(34 * self.s)
        return ImageTk.PhotoImage(Image.open(path).resize((size, size), Image.LANCZOS), master=self.root)

    def _rebuild_ui(self) -> None:
        """Theme or size changed: rebuild every widget with the new look."""
        for widget in (self.header, self.summary, self.notice, self.toolbar, self.body):
            widget.destroy()
        self.toast.destroy()
        self.tooltips.hide()
        self.rows, self.layout_key, self.sized_for = {}, None, None
        self._cancel_fold()
        self.list_folded = False
        self._apply_look()
        self._build()
        self.wm.scale = self.s
        self.wm.set_width(self.win_w)
        t.style_titlebar(self.root)
        self._rebuild_surfaces()
        if self.snapshot is None:
            self._show_skeleton()
        self._render()

    # ----- chrome -----
    def _build(self) -> None:
        r, s = self.root, self.s
        r.title(t.APP_NAME)
        r.configure(bg=t.BG)
        r.resizable(True, True)
        r.minsize(self.win_w, int(260 * s))
        icon = resource_path("logo.ico")
        if icon.exists():
            r.iconbitmap(default=str(icon))

        def bar(height: float) -> tk.Canvas:
            return tk.Canvas(r, width=self.win_w, height=int(height * s), bg=t.BG, highlightthickness=0)

        self.header, self.summary, self.notice, self.toolbar = bar(HEADER_H), bar(SUMMARY_H), bar(1), bar(TOOLBAR_H)
        self.header.pack(fill="x")
        self.summary.pack(fill="x")
        self.toolbar.pack(fill="x")
        self.body = tk.Canvas(r, width=self.win_w, bg=t.BG, highlightthickness=0, bd=0)
        self.body.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.body, bg=t.BG)
        self.inner_id = self.body.create_window(self.margin, int(6 * s), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self._update_scrollregion())
        self.body.bind("<Configure>", self._on_body_resize)
        self.toast = Toast(r, self.ui)
        self.tooltips = Tooltips(r, self.ui)
        r.fox_tooltips = self.tooltips
        self._build_list_widgets()
        self._build_search()
        r.bind_all("<MouseWheel>", self._on_wheel)
        self._bind_keys()
        self._draw_chrome()

    def _draw_chrome(self) -> None:
        self._draw_header()
        self._draw_summary()
        self._draw_notices()
        self._draw_toolbar()

    def _on_window_resize(self, event: tk.Event) -> None:
        """The window got wider or narrower: the header and summary follow, even with the list folded
        away. (Bound on the root: reset_canvas would drop a binding on the summary canvas itself.)"""
        if event.widget is not self.root or event.width == getattr(self, "window_width", None):
            return
        self.window_width = event.width
        self._draw_header()
        self._draw_summary()
        if self.snapshot is not None:
            self._fit_height()

    def _changed(self, name: str, key: tuple) -> bool:
        """True (and remembers the key) when a chrome area needs redrawing."""
        key = (*key, self._view_width())
        if self.chrome_keys.get(name) == key:
            return False
        self.chrome_keys[name] = key
        return True

    def _view_width(self) -> int:
        return max(self.root.winfo_width(), self.win_w)

    def _draw_header(self) -> None:
        if not self._changed("header", (self.status, self.loading, self.pinned)):
            return
        h, s, f = self.header, self.s, self.fonts
        reset_canvas(h)
        x, cy = self.margin, 34 * s
        if self.logo:
            h.create_image(x, cy, image=self.logo, anchor="w")
            x += 44 * s
        right = self._view_width() - self.margin
        size = HEADER_BUTTON * s
        buttons = [
            ("refresh", ICON_REFRESH, t.FAINT if self.loading else t.MUTED, self.refresh, "Refresh now (F5)"),
            ("settings", ICON_SETTINGS, t.MUTED, self.open_settings, "Settings"),
            ("pin", ICON_PINNED if self.pinned else ICON_PIN, t.BRAND if self.pinned else t.MUTED,
             self.toggle_pin, "Unpin" if self.pinned else "Keep on top of other windows (Ctrl+T)"),
            ("add", ICON_ADD, t.MUTED, self._ask_add_account, "Add an account"),
        ]
        for tag, icon, fg, command, tip in buttons:
            canvas_button(h, self.ui, (right - size, cy - size / 2, right, cy + size / 2), tag=tag,
                          icon=icon, fg=fg, bg=t.BG, hover=t.SURFACE_2, command=command, tip=tip)
            right -= size + 2 * s
        room = right - x - 4 * s
        h.create_text(x, cy - 9 * s, text=t.ellipsize(f.title, t.APP_NAME, room), anchor="w", fill=t.TEXT, font=f.title)
        h.create_text(x, cy + 11 * s, text=t.ellipsize(f.small, self.status, room), anchor="w", fill=t.FAINT,
                      font=f.small)

    def _draw_summary(self) -> None:
        if self._ag_available():                 # Claude and Gemini: the "In use now" card
            self._draw_in_use_card()
            return
        accounts = self._accounts()
        now = datetime.now(timezone.utc)
        active = self._active_account()
        best = self._account_by_number(recommend(accounts, now) or -1)
        auto_on, level = self.settings.auto_switch, auto_rule.level_text(self._auto_level())
        cols = [
            ("ACTIVE NOW", self._with_plan(active), "BRAND", icons.PERSON),
            ("BEST NEXT", best.name if best else "—", "GREEN" if best else "MUTED", icons.ARROW_UP),
            ("AUTO-SWITCH", f"On · {level} of 5h" if auto_on else "Off",
             "GREEN" if auto_on else "MUTED", icons.SWITCH),
        ]
        if not self._changed("summary", (*cols, best.number if best else None, self.settings.main_email)):
            return
        c, s, f = self.summary, self.s, self.fonts
        reset_canvas(c)
        w = self._view_width() - 2 * self.margin
        h = (SUMMARY_H - 8) * s
        c.configure(height=int(SUMMARY_H * s))
        put(c, self.margin, 0, self.shapes.rounded(w, h, 12 * s, t.SURFACE_2))
        col_w = w / len(cols)
        for i, (label, value, token, icon) in enumerate(cols):
            x = self.margin + col_w * i + 14 * s
            tags = ("best",) if label == "BEST NEXT" and best else ("auto",) if label == "AUTO-SWITCH" else ()
            if i == 0:
                draw_logo(c, self.ui, x, 16 * s, "claude", 11, tags=tags)
            else:
                c.create_text(x + 5 * s, 16 * s, text=icon, fill=t.FAINT, font=f.icon_small, tags=tags)
            c.create_text(x + 15 * s, 16 * s, text=label, anchor="w", fill=t.FAINT, font=f.tiny, tags=tags)
            c.create_text(x, 33 * s, text=t.ellipsize(f.strong, value, col_w - 22 * s), anchor="w",
                          fill=t.color(token), font=f.strong, tags=tags)
            if i:
                lx = self.margin + col_w * i
                c.create_line(lx, 12 * s, lx, h - 12 * s, fill=t.EDGE)
        if best:
            hover_bind(c, "best", tip=f"Click to switch to {best.name} (Ctrl+B)")
            c.tag_bind("best", "<ButtonRelease-1>", lambda _e: self._ask_switch(best))
        main = self._main_account()
        main_note = f", main account {main.name}" if main else ""
        hover_bind(c, "auto", tip=f"On at {level}{main_note}. Click to turn off" if auto_on
                   else f"Click to switch automatically at {level} of the 5-hour limit")
        c.tag_bind("auto", "<ButtonRelease-1>", lambda _e: self.apply_setting("auto_switch", not auto_on))

    def _notices(self) -> list[Notice]:
        snap = self.snapshot
        if snap is None:
            return []
        notices: list[Notice] = []
        attention = self._logins_needing_attention()
        if len(attention) >= 2:
            notices.append(Notice("warn", f"{len(attention)} logins need attention soon.",
                                  "Re-login all", self._ask_relogin_all))
        if self.cswap_too_old():
            notices.append(Notice("warn", f"{TOOL_NAME} {self.cswap_version} on this PC is too old for this app "
                                          f"(needs {MIN_VERSION}+). Update it with: {UPGRADE_HINT}"))
        if self.app_update_available():
            notices.append(Notice("info", self.app_busy or f"{t.APP_NAME} {self.app_release.version} is available.",
                                  None if self.app_busy else "Update", self._ask_update_app))
        notices += [Notice("info", text) for text in snap.notices]
        return notices

    def _draw_notices(self) -> None:
        notices = self._notices()
        if not self._changed("notices", tuple((n.severity, n.text, n.action) for n in notices)):
            return
        c, s, f = self.notice, self.s, self.fonts
        reset_canvas(c)
        if not notices:
            c.pack_forget()
            return
        row_h = NOTICE_ROW_H * s
        c.configure(height=int(row_h * len(notices)))
        c.pack(fill="x", after=self.summary)
        w = self._view_width() - 2 * self.margin
        for i, notice in enumerate(notices):
            y = row_h * i
            warn = notice.severity == "warn"
            color, tint = (t.AMBER, t.AMBER_SOFT) if warn else (t.BLUE, t.BLUE_SOFT)
            put(c, self.margin, y, self.shapes.rounded(w, row_h - 6 * s, 10 * s, tint))
            cy = y + (row_h - 6 * s) / 2
            c.create_text(self.margin + 18 * s, cy, text=ICON_WARN if warn else ICON_INFO, fill=color, font=f.icon_small)
            right = self.margin + w - 8 * s
            if notice.action and notice.command:
                bw = f.strong.measure(notice.action) + 26 * s
                bg, hover = (t.WARN_SOLID, t.WARN_SOLID_HOVER) if warn else (t.BLUE, t.BLUE_HOVER)
                canvas_button(c, self.ui, (right - bw, cy - 13 * s, right, cy + 13 * s), tag=f"notice{i}",
                              label=notice.action, fg=t.ON_SOLID if warn else t.BG, bg=bg, hover=hover,
                              radius=7 * s, command=notice.command)
                right -= bw + 8 * s
            text = t.ellipsize(f.small, notice.text, right - self.margin - 34 * s)
            c.create_text(self.margin + 34 * s, cy, text=text, anchor="w", fill=t.TEXT, font=f.small)

    def _redraw_notices(self) -> None:
        self.chrome_keys.pop("notices", None)
        self._draw_notices()
        if self.snapshot is not None:           # the notice bar changes the window height
            self._fit_height()

    # ----- window size memory -----
    def _on_normal_geometry(self, geo: Geometry) -> None:
        # Folded to the card, the window is short: keep the height it had with the list.
        height = self.settings.height if self.list_folded else geo.height
        self.settings = self.settings.with_changes(x=geo.x, y=geo.y, height=height)
        self._save_settings()

    # ----- data refresh -----
    def _refresh_interval(self) -> int:
        # Auto-switch (Claude's or Gemini's) needs fresh numbers even from the tray: the 5-hour limit moves fast.
        auto = self.settings.auto_switch or self.settings.ag_auto_switch
        if self._window_visible() or auto or self._surface_open():
            return REFRESH_VISIBLE_MS
        return REFRESH_HIDDEN_MS

    def _reschedule_refresh(self) -> None:
        """Re-arm the refresh timer with the current interval (unless a fetch is running)."""
        if self.loading or self.refresh_job is None:
            return
        self.root.after_cancel(self.refresh_job)
        self.refresh_job = self.root.after(self._refresh_interval(), self._timed_refresh)

    def refresh(self) -> None:
        if self.loading:
            self.refresh_pending = True
            return
        if self.refresh_job is not None:
            self.root.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.loading = True
        self.refresh_pending = False
        self._start_antigravity_load()      # its own thread: a slow Google check never holds up the Claude list
        self.status = "Refreshing…" if self.snapshot else "Loading…"
        self._draw_header()
        if self.snapshot is None:
            self._show_skeleton()
        threading.Thread(target=self._fetch_worker, daemon=True).start()

    def _fetch_worker(self) -> None:
        try:
            result: tuple[str, object] = ("snapshot", self.services.load())
        except CswapError as exc:
            result = ("error", str(exc))
        except Exception as exc:  # show anything unexpected instead of dying silently
            error_log.log_exception("fetch worker", exc)
            result = ("error", f"Unexpected error: {exc}")
        self.results.put(result)

    def _poll(self) -> None:
        if self.closing:
            return
        try:
            self._drain(self.results, lambda item: self._handle_result(*item))
            self._drain(self.tray_commands, self._handle_tray)
            if not self.closing:
                self._poll_login()
                self._poll_system()
        finally:                      # one failing step must not stop the loop for good
            if not self.closing:
                self.root.after(POLL_MS, self._poll)

    def _drain(self, source: queue.Queue, handler: Callable[[tuple], None]) -> None:
        while not self.closing:
            try:
                item = source.get_nowait()
            except queue.Empty:
                return
            handler(item)

    def _handle_result(self, kind: str, payload: object) -> None:
        if kind == "snapshot" and isinstance(payload, Snapshot):
            previous, self.snapshot = self.snapshot, payload
            self.loading = False
            self.status = self._status_text()
            self.history.add(payload)
            self._render()
            self._after_snapshot(previous, payload)
            self._after_fetch()
        elif kind == "error":
            self.loading = False
            self._render_error(str(payload))
            self._after_fetch()
        elif kind == "antigravity":
            self._on_antigravity(payload)
        elif kind == "ag_unsure":
            self._ask_if_followed(payload)
        elif kind == "versions":
            self._on_versions(payload)
        elif kind.startswith("app_"):
            self._on_app_result(kind, payload)
        elif kind in ("action", "switched", "ag_switched"):
            ok, message = payload  # type: ignore[misc]
            if kind == "switched":
                self.switching = False
            if kind == "ag_switched":
                self.ag_switching = False
            self._report(message, ok)
            self.refresh()

    def _status_text(self) -> str:
        if self.snapshot is None:
            return "Loading…"
        return f"Updated {self.snapshot.taken_at.astimezone().strftime('%H:%M')} · every minute"

    def _after_fetch(self) -> None:
        """Exactly one auto-refresh timer; catch up at once if a refresh was asked for mid-fetch."""
        if self.refresh_pending:
            self.refresh()
            return
        if self.refresh_job is not None:
            self.root.after_cancel(self.refresh_job)
        self.refresh_job = self.root.after(self._refresh_interval(), self._timed_refresh)

    def _timed_refresh(self) -> None:
        self.refresh_job = None
        self.refresh()

    def _tick(self) -> None:
        if self.closing:
            return
        if self.snapshot and not self.loading:
            if self._window_visible():
                self._render()
            else:
                self._update_surfaces()
        self._maybe_recheck_app()
        self.root.after(TICK_MS, self._tick)

    def _collect_garbage(self) -> None:
        """Free reference cycles here, on the Tk thread (see FoXUsageSwap.pyw: automatic collection is off)."""
        if self.closing:
            return
        if not gc.isenabled():
            gc.collect()
        self.root.after(GC_MS, self._collect_garbage)

    # ----- rendering -----
    def _history_for(self, acct: Account, now: datetime) -> tuple:
        return tuple((w.label, self.history.peaks(acct.email, w.label, now, GRAPH_DAYS, GRAPH_POINTS))
                     for w in acct.windows)

    def _card_view(self, acct: Account, now: datetime, best: int | None) -> CardView:
        expanded = self.settings.is_expanded(acct.email) and not self.settings.compact
        auto_pct = self._auto_level(acct) if self.settings.auto_switch and acct.active else None
        return CardView(
            account=acct, minute=int(now.timestamp() // 60), width=self.card_w,
            recommended=acct.number == best, expanded=expanded,
            note=self.settings.note_for(acct.email), problem=describe_problem(acct, now),
            history=self._history_for(acct, now) if expanded else (),
            auto_pct=auto_pct,
            main=self.settings.main_email is not None and acct.email.lower() == self.settings.main_email,
            app_level=float(self.settings.auto_switch_pct),
        )

    def _card_actions(self) -> CardActions:
        details = DetailActions(toggle_pause=self._toggle_pause, edit_threshold=self._ask_threshold,
                                edit_priority=self._ask_priority, edit_note=self._ask_note,
                                map_folder=self._ask_map_folder, unmap_folder=self._unmap_folder)
        return CardActions(
            switch=self._ask_switch, relogin=self._ask_relogin, rename=self._ask_rename,
            toggle_details=self._toggle_details, menu=self._open_menu, details=details,
            drag_start=self._drag_start, drag_move=self._drag_move, drag_end=self._drag_end,
        )

    def _render(self) -> None:
        snap = self.snapshot
        if snap is None or self.drag is not None or self.closing:
            return
        now = datetime.now(timezone.utc)
        self.status = self._status_text() if not self.loading else self.status
        self._draw_chrome()
        self.shown = self._visible_accounts(now) if self._shows_claude() else []
        self.ag_shown = self._visible_ag(now)
        kind = "row" if self.settings.compact else "card"
        maker = CompactRow if self.settings.compact else AccountCard
        wanted: dict[int | str, str] = {a.number: kind for a in self.shown}
        wanted.update({a.key: self._ag_kind() for a in self.ag_shown})
        for key, widget in list(self.rows.items()):
            if wanted.get(key) != widget.kind:
                widget.destroy()
                del self.rows[key]
        best = recommend(snap.accounts, now)
        actions = self._card_actions()
        for acct in self.shown:
            widget = self.rows.get(acct.number)
            if widget is None:
                widget = self.rows[acct.number] = maker(self.inner, self.ui, actions)
            widget.show(self._card_view(acct, now, best), now)
        self._render_ag(now)
        self._sync_fold()
        self._layout(kind)
        self._update_surfaces()

    def _render_error(self, message: str) -> None:
        self.status = "Could not read the accounts"
        self._draw_header()
        if self.snapshot is None:
            for child in self.inner.grid_slaves():
                child.grid_forget()
            self.layout_key = None
            self._draw_message("The accounts could not be read", message)
            self.message.grid(row=0, column=0, pady=(0, self.gap))
        else:
            self.toast.show(message, "error")
