"""FoX CSwap Usage: a small Windows dashboard for every cswap account.

Run without a console:  pythonw FoXCSwapUsage.pyw
Keys: F5 refresh, Ctrl+T toggle always-on-top.
Opens on the right monitor; maximize fills the left monitor. Closing the
window keeps it running in the system tray (right-click the fox to quit).
"""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

from PIL import Image, ImageTk  # noqa: E402

import app_settings as cfg  # noqa: E402
import error_log  # noqa: E402
import ui_theme as t  # noqa: E402
from app_actions import ActionsMixin  # noqa: E402
from cswap_data import (  # noqa: E402
    Account, CswapError, Snapshot, effective_pct, load_snapshot, recommend,
)
from cswap_profile import enrich  # noqa: E402
from tray import TrayAccount, TrayIcon, TrayState  # noqa: E402
from ui_card import AccountCard, CardActions  # noqa: E402
from ui_shapes import Shapes  # noqa: E402
from ui_widgets import Toast, canvas_button  # noqa: E402
from window_manager import Geometry, WindowManager  # noqa: E402

REFRESH_MS = 60_000
TICK_MS = 30_000
POLL_MS = 150
SAVE_DELAY_MS = 800
CARD_WIDTH = 372
MARGIN = 14
CARD_GAP = 12
HEADER_H = 64
SUMMARY_H = 58
DEFAULT_HEIGHT = 640
EXPIRY_ALERT_DAYS = 3
LOGO_FILE = APP_DIR / "fox_cswap.png"
ICON_FILE = APP_DIR / "fox_cswap.ico"

ICON_REFRESH = ""
ICON_PIN = ""
ICON_PINNED = ""
ICON_ADD = ""


class FoxCswapApp(ActionsMixin):
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.s = root.winfo_fpixels("1i") / 96.0
        self.fonts = t.load_fonts(root)
        self.shapes = Shapes(root)
        self.settings = cfg.load()
        self.card_w = int(CARD_WIDTH * self.s)
        self.margin = int(MARGIN * self.s)
        self.gap = int(CARD_GAP * self.s)
        self.win_w = self.card_w + 2 * self.margin
        self.results: queue.Queue[tuple[str, object]] = queue.Queue()
        self.tray_commands: queue.Queue[tuple] = queue.Queue()
        self.loading = False
        self.pinned = self.settings.pinned
        self.snapshot: Snapshot | None = None
        self.status = "Loading…"
        self.sized_for: int | None = None
        self.columns = 1
        self.cell_count = 1
        self.login_proc: subprocess.Popen | None = None
        self.refresh_job: str | None = None
        self.save_job: str | None = None
        self.refresh_pending = False
        self.switching = False
        self.closing = False
        self.logo = self._load_logo()
        self._build()
        self.toast = Toast(root, self.shapes, self.fonts, self.s)
        error_log.install(root, lambda msg: self.toast.show(msg, "error"))
        self.wm = WindowManager(root, self.s, self._on_normal_geometry)
        self.wm.place_initial(self.win_w, self.settings.height or int(DEFAULT_HEIGHT * self.s),
                              self.settings.x, self.settings.y)
        self.tray = TrayIcon(LOGO_FILE, self.tray_commands)
        self.has_tray = self.tray.start()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.attributes("-topmost", self.pinned)
        self.refresh()
        root.after(POLL_MS, self._poll)
        root.after(TICK_MS, self._tick)

    def _load_logo(self) -> ImageTk.PhotoImage | None:
        if not LOGO_FILE.exists():
            return None
        size = int(34 * self.s)
        return ImageTk.PhotoImage(Image.open(LOGO_FILE).resize((size, size), Image.LANCZOS), master=self.root)

    # ----- chrome -----
    def _build(self) -> None:
        r = self.root
        r.title(t.APP_NAME)
        r.configure(bg=t.BG)
        r.resizable(True, True)
        r.minsize(self.win_w, int(260 * self.s))
        if ICON_FILE.exists():
            r.iconbitmap(default=str(ICON_FILE))
        self.header = tk.Canvas(r, width=self.win_w, height=int(HEADER_H * self.s), bg=t.BG, highlightthickness=0)
        self.header.pack(fill="x")
        self.summary = tk.Canvas(r, width=self.win_w, height=int(SUMMARY_H * self.s), bg=t.BG, highlightthickness=0)
        self.summary.pack(fill="x")
        self.body = tk.Canvas(r, width=self.win_w, bg=t.BG, highlightthickness=0, bd=0)
        self.body.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.body, bg=t.BG)
        self.inner_id = self.body.create_window(self.margin, int(10 * self.s), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self._update_scrollregion())
        self.body.bind("<Configure>", self._on_body_resize)
        r.bind_all("<MouseWheel>", self._on_wheel)
        r.bind("<F5>", lambda _e: self.refresh())
        r.bind("<Control-t>", lambda _e: self.toggle_pin())
        self._draw_header()
        self._draw_summary()

    def _view_width(self) -> int:
        return max(self.root.winfo_width(), self.win_w)

    def _update_scrollregion(self) -> None:
        bbox = self.body.bbox("all")
        if bbox:
            self.body.configure(scrollregion=(0, 0, bbox[2], bbox[3] + int(8 * self.s)))

    def _on_body_resize(self, event: tk.Event) -> None:
        columns = max(1, (event.width - 2 * self.margin + self.gap) // (self.card_w + self.gap))
        self._draw_header()
        self._draw_summary()
        if columns != self.columns:
            self.columns = columns
            self._render()
        else:
            self._center_cards()

    def _center_cards(self) -> None:
        used = max(1, min(self.columns, self.cell_count))
        content = used * self.card_w + (used - 1) * self.gap
        x = max(self.margin, (self.body.winfo_width() - content) // 2)
        self.body.coords(self.inner_id, x, int(10 * self.s))

    def _draw_header(self) -> None:
        h, s, f = self.header, self.s, self.fonts
        h.delete("all")
        x = self.margin
        cy = 34 * s
        if self.logo:
            h.create_image(x, cy, image=self.logo, anchor="w")
            x += 44 * s
        h.create_text(x, cy - 9 * s, text=t.APP_NAME, anchor="w", fill=t.TEXT, font=f.title)
        h.create_text(x, cy + 11 * s, text=self.status, anchor="w", fill=t.FAINT, font=f.small)
        right = self._view_width() - self.margin
        size = 32 * s
        buttons = [
            ("refresh", ICON_REFRESH, t.FAINT if self.loading else t.MUTED, self.refresh),
            ("pin", ICON_PINNED if self.pinned else ICON_PIN, t.BRAND if self.pinned else t.MUTED, self.toggle_pin),
            ("add", ICON_ADD, t.MUTED, self._ask_add_account),
        ]
        for tag, icon, fg, command in buttons:
            canvas_button(h, self.shapes, f, (right - size, cy - size / 2, right, cy + size / 2), tag=tag,
                          icon=icon, fg=fg, bg=t.BG, hover=t.SURFACE_2, radius=8 * s, command=command)
            right -= size + 4 * s

    def _draw_summary(self) -> None:
        c, s, f = self.summary, self.s, self.fonts
        c.delete("all")
        w = self._view_width() - 2 * self.margin
        h = (SUMMARY_H - 8) * s
        c.create_image(self.margin, 0, image=self.shapes.rounded(w, h, 12 * s, t.SURFACE_2), anchor="nw")
        accounts = self._accounts()
        now = datetime.now(timezone.utc)
        active = self._active_account()
        best = self._account_by_number(recommend(accounts, now) or -1)
        cols = [
            ("ACTIVE NOW", self._with_plan(active), t.BRAND),
            ("BEST NEXT", best.name if best else "—", t.GREEN if best else t.MUTED),
            ("ACCOUNTS", str(len(accounts)) if self.snapshot else "—", t.TEXT),
        ]
        col_w = w / len(cols)
        for i, (label, value, color) in enumerate(cols):
            x = self.margin + col_w * i + 14 * s
            c.create_text(x, 16 * s, text=label, anchor="w", fill=t.FAINT, font=f.tiny)
            c.create_text(x, 33 * s, text=t.ellipsize(f.strong, value, col_w - 22 * s), anchor="w",
                          fill=color, font=f.strong)
            if i:
                lx = self.margin + col_w * i
                c.create_line(lx, 12 * s, lx, h - 12 * s, fill=t.EDGE)

    @staticmethod
    def _with_plan(acct: Account | None) -> str:
        if acct is None:
            return "—"
        return f"{acct.name} · {acct.plan.label}" if acct.plan else acct.name

    def toggle_pin(self) -> None:
        self.pinned = not self.pinned
        self.root.attributes("-topmost", self.pinned)
        self.settings = self.settings.with_changes(pinned=self.pinned)
        self._save_settings()
        self._draw_header()
        self._update_tray()
        self.toast.show("Pinned on top" if self.pinned else "Unpinned", "info")

    def _on_wheel(self, event: tk.Event) -> None:
        if self.inner.winfo_height() > self.body.winfo_height():
            self.body.yview_scroll(int(-event.delta / 120), "units")

    # ----- window / tray -----
    def show_window(self) -> None:
        self.wm.show()

    def _toggle_window(self) -> None:
        if self.root.state() == "withdrawn":
            self.show_window()
        else:
            self.root.withdraw()

    def _on_close(self) -> None:
        if not (self.has_tray and self.settings.close_to_tray):
            self.quit()
            return
        self.root.withdraw()
        if not self.settings.tray_hint_shown:
            self.tray.notify("Still running in the tray. Right-click the fox icon to quit.")
            self.settings = self.settings.with_changes(tray_hint_shown=True)
            self._save_settings()

    def quit(self) -> None:
        self.closing = True
        self._save_settings(now=True)
        self.tray.stop()
        self.root.destroy()

    def _on_normal_geometry(self, geo: Geometry) -> None:
        self.settings = self.settings.with_changes(x=geo.x, y=geo.y, height=geo.height)
        self._save_settings()

    def _save_settings(self, now: bool = False) -> None:
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        if now:
            cfg.save(self.settings)
        else:
            self.save_job = self.root.after(SAVE_DELAY_MS, lambda: self._save_settings(now=True))

    def _handle_tray(self, command: tuple) -> None:
        name = command[0]
        if name == "toggle":
            self._toggle_window()
        elif name == "refresh":
            self.refresh()
        elif name == "switch":
            acct = self._account_by_number(int(command[1]))
            if acct and not acct.active:
                self._ask_switch(acct)
        elif name == "pin":
            self.toggle_pin()
        elif name == "add":
            self._ask_add_account()
        elif name == "quit":
            self.quit()

    def _update_tray(self) -> None:
        if not self.has_tray:
            return
        active = self._active_account()
        now = datetime.now(timezone.utc)
        if active is None:
            tooltip, status = "FoX CSwap Usage", "idle"
        else:
            parts = [f"{w.label} {effective_pct(w, now):.0f}%" for w in active.windows]
            tooltip = f"{self._with_plan(active)}\n" + (" · ".join(parts) or "no usage data")
            worst = max((effective_pct(w, now) for w in active.windows), default=None)
            if active.needs_relogin:
                status = "bad"
            elif worst is None:
                status = "idle"
            else:
                status = "bad" if worst >= t.CRIT_PCT else "warn" if worst >= t.WARN_PCT else "ok"
        accounts = tuple(TrayAccount(a.number, a.name, a.active) for a in self._ordered_accounts())
        self.tray.update(TrayState(tooltip=tooltip, status=status, accounts=accounts, pinned=self.pinned))

    def _check_alerts(self) -> None:
        """One tray notification per account for re-login needed / login expiring soon."""
        if not self.has_tray or not self.snapshot:
            return
        now = datetime.now(timezone.utc)
        notified = list(self.settings.notified)
        for acct in self.snapshot.accounts:
            exp = acct.login_expires_at
            if acct.needs_relogin:
                key, msg = f"{acct.email}|relogin|{now.date()}", f"{acct.name} needs a re-login. Open the app and press Re-login."
            elif exp and 0 < (exp - now).total_seconds() < EXPIRY_ALERT_DAYS * 86400:
                days = max(1, int((exp - now).total_seconds() // 86400))
                key = f"{acct.email}|expiry|{exp.date()}"
                msg = f"{acct.name}'s login expires in {days} day{'s' if days != 1 else ''}. Re-login from the app to keep it working."
            else:
                continue
            if key not in notified:
                self.tray.notify(msg)
                notified.append(key)
        if len(notified) != len(self.settings.notified):
            self.settings = self.settings.with_changes(notified=tuple(notified[-50:]))
            self._save_settings()

    # ----- background work -----
    def refresh(self) -> None:
        if self.loading:
            self.refresh_pending = True
            return
        if self.refresh_job is not None:
            self.root.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.loading = True
        self.refresh_pending = False
        self.status = "Refreshing…" if self.snapshot else "Loading…"
        self._draw_header()
        threading.Thread(target=self._fetch_worker, daemon=True).start()

    def _fetch_worker(self) -> None:
        try:
            self.results.put(("snapshot", enrich(load_snapshot())))
        except CswapError as exc:
            self.results.put(("error", str(exc)))
        except Exception as exc:  # show anything unexpected instead of dying silently
            self.results.put(("error", f"Unexpected error: {exc}"))

    def _poll(self) -> None:
        for source, handler in ((self.results, self._handle_result), (self.tray_commands, self._handle_tray)):
            while not self.closing:
                try:
                    item = source.get_nowait()
                except queue.Empty:
                    break
                if source is self.results:
                    handler(*item)
                else:
                    handler(item)
        if self.closing:
            return
        if self.login_proc is not None and self.login_proc.poll() is not None:
            code = self.login_proc.returncode
            self.login_proc = None
            self.toast.show("Sign-in finished" if code == 0 else "Sign-in window closed",
                            "ok" if code == 0 else "info")
            self.refresh()
        self.root.after(POLL_MS, self._poll)

    def _handle_result(self, kind: str, payload: object) -> None:
        if kind == "snapshot" and isinstance(payload, Snapshot):
            self.loading = False
            self.snapshot = payload
            self._render()
            self._check_alerts()
            self._after_fetch()
        elif kind == "error":
            self.loading = False
            self._render_error(str(payload))
            self._after_fetch()
        elif kind in ("action", "switched"):
            ok, message = payload  # type: ignore[misc]
            if kind == "switched":
                self.switching = False
            self.toast.show(message, "ok" if ok else "error")
            self.refresh()

    def _after_fetch(self) -> None:
        if self.refresh_pending:
            self.refresh()
            return
        if self.refresh_job is not None:
            self.root.after_cancel(self.refresh_job)
        self.refresh_job = self.root.after(REFRESH_MS, self._timed_refresh)

    def _timed_refresh(self) -> None:
        self.refresh_job = None
        self.refresh()

    def _tick(self) -> None:
        if self.closing:
            return
        if self.snapshot and not self.loading:
            self._render()
        self.root.after(TICK_MS, self._tick)

    # ----- rendering -----
    def _render(self) -> None:
        snap = self.snapshot
        if snap is None:
            return
        now = datetime.now(timezone.utc)
        count = len(snap.accounts)
        self.status = f"Updated {snap.taken_at.astimezone().strftime('%H:%M')} · auto every minute"
        self._draw_header()
        self._draw_summary()
        scroll_top = self.body.yview()[0]
        old = list(self.inner.winfo_children())
        best = recommend(snap.accounts, now)
        actions = CardActions(copy=self._copy, switch=self._ask_switch, relogin=self._ask_relogin,
                              rename=self._ask_rename, toggle_details=self._toggle_details,
                              menu=self._open_menu)
        widgets: list[tk.Widget] = []
        if not count:
            widgets.append(self._message_card("No accounts yet", "Press + to add your first Claude account."))
        for acct in self._ordered_accounts():
            widgets.append(AccountCard(
                self.inner, acct, shapes=self.shapes, fonts=self.fonts, scale=self.s, width=self.card_w,
                now=now, recommended=acct.number == best, actions=actions,
                expanded=self.settings.is_expanded(acct.email)))
        widgets.append(self._add_account_button())
        self.cell_count = len(widgets)
        for i, widget in enumerate(widgets):
            row, col = divmod(i, self.columns)
            widget.grid(row=row, column=col, sticky="n",
                        padx=(0 if col == 0 else self.gap, 0), pady=(0, self.gap))
        for child in old:
            child.destroy()
        self._center_cards()
        self._fit_height(count)
        self.root.update_idletasks()
        self._update_scrollregion()
        self.body.yview_moveto(scroll_top)
        self._update_tray()

    def _render_error(self, message: str) -> None:
        self.status = "Could not read cswap"
        self._draw_header()
        if self.snapshot is None:
            for child in self.inner.winfo_children():
                child.destroy()
            self._message_card("cswap did not respond", message).grid(row=0, column=0)
        else:
            self.toast.show(message, "error")

    def _message_card(self, title: str, detail: str) -> tk.Canvas:
        s, f = self.s, self.fonts
        h = int(90 * s)
        c = tk.Canvas(self.inner, width=self.card_w, height=h, bg=t.BG, highlightthickness=0)
        c.create_image(0, 0, image=self.shapes.rounded(self.card_w, h, 16 * s, t.SURFACE, t.EDGE, s), anchor="nw")
        c.create_text(18 * s, 28 * s, text=title, anchor="w", fill=t.TEXT, font=f.name)
        c.create_text(18 * s, 58 * s, text=detail, anchor="w", fill=t.MUTED, font=f.small, width=self.card_w - 36 * s)
        return c

    def _add_account_button(self) -> tk.Canvas:
        s = self.s
        h = int(46 * s)
        c = tk.Canvas(self.inner, width=self.card_w, height=h, bg=t.BG, highlightthickness=0)
        canvas_button(c, self.shapes, self.fonts, (0, 0, self.card_w, h), tag="add",
                      label="Add account", icon=ICON_ADD, fg=t.MUTED, bg=t.SURFACE,
                      hover=t.SURFACE_2, radius=14 * s, command=self._ask_add_account)
        return c

    def _fit_height(self, count: int) -> None:
        """Grow/shrink to fit when the number of accounts changes (unless the user sized it)."""
        if self.sized_for == count or self.columns > 1:
            return
        first = self.sized_for is None
        self.sized_for = count
        if first and self.settings.height:
            return  # keep the height the user chose last time
        self.root.update_idletasks()
        chrome = self.header.winfo_reqheight() + self.summary.winfo_reqheight()
        self.wm.set_height(self.inner.winfo_reqheight() + chrome + int(24 * self.s))


def main() -> None:
    t.enable_dpi_awareness()
    t.set_app_id()
    root = tk.Tk()
    root.withdraw()
    app = FoxCswapApp(root)
    root.update_idletasks()
    t.style_titlebar(root)
    root.deiconify()
    root.app = app  # keep a reference for the window's lifetime
    root.mainloop()


if __name__ == "__main__":
    main()
