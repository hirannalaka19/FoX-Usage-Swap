"""Card info row (checked / login expiry / Details toggle) and the details panel."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import ui_theme as t
from cswap_data import Account, format_age, format_date, format_until
from ui_shapes import put
from ui_widgets import canvas_button

ICON_DOWN = ""
ICON_UP = ""
ICON_CLOCK = ""
ICON_KEY = ""

SEVERITY_TOKENS = {"ok": "MUTED", "warn": "AMBER", "bad": "RED", "unknown": "FAINT"}
GRAPH_TOKENS = {"7d": "BRAND", "5h": "BLUE"}
GRAPH_NAMES = {"7d": "7-day", "5h": "5-hour"}

History = tuple[tuple[str, tuple[tuple[float, float], ...]], ...]   # ((label, points), ...)


@dataclass(frozen=True)
class DetailActions:
    toggle_pause: Callable[[Account], None]
    edit_threshold: Callable[[Account], None]
    edit_priority: Callable[[Account], None]
    edit_note: Callable[[Account], None]
    map_folder: Callable[[Account], None]
    unmap_folder: Callable[[Account, str], None]


@dataclass(frozen=True)
class Row:
    label: str
    value: str
    token: str = "TEXT"
    action: str | None = None
    command: Callable[[], None] | None = None


def draw_info_row(canvas: tk.Canvas, ui: t.Ui, *, account: Account, now: datetime, x1: float,
                  x2: float, y: float, expanded: bool, on_toggle: Callable[[], None]) -> float:
    """'checked 2m ago · login 29 days' + Details toggle. Returns next y."""
    s, f = ui.s, ui.fonts
    cy = y + 13 * s
    bw = f.small.measure("Details") + 34 * s
    canvas_button(canvas, ui, (x2 - bw, y, x2, y + 26 * s), tag="details", label="Details",
                  icon=ICON_UP if expanded else ICON_DOWN, fg=t.MUTED, radius=7 * s, font=f.small,
                  command=on_toggle, tip="Hide details" if expanded else "Plan, history, notes and auto-switch settings")
    x = x1
    checked = "never checked" if account.fetched_at is None else f"checked {format_age(account.fetched_at, now)}"
    canvas.create_text(x, cy, text=ICON_CLOCK, anchor="w", fill=t.FAINT, font=f.icon_small)
    x += f.icon_small.measure(ICON_CLOCK) + 5 * s
    canvas.create_text(x, cy, text=checked, anchor="w", fill=t.FAINT, font=f.small)
    x += f.small.measure(checked) + 12 * s
    text, severity = format_until(account.login_expires_at, now)
    short = text.replace("Login expires in ", "login ").replace("Login expires within the hour", "login < 1h")
    room = x2 - bw - 8 * s - x - f.icon_small.measure(ICON_KEY) - 5 * s
    color = t.color(SEVERITY_TOKENS[severity])
    canvas.create_text(x, cy, text=ICON_KEY, anchor="w", fill=color, font=f.icon_small)
    x += f.icon_small.measure(ICON_KEY) + 5 * s
    canvas.create_text(x, cy, text=t.ellipsize(f.small, short, room), anchor="w", fill=color, font=f.small)
    return y + 26 * s


def _profile_rows(account: Account, now: datetime) -> list[Row]:
    p = account.profile
    rows = [
        Row("Plan", account.plan.label if account.plan else "Unknown"),
        Row("Role", (p.role or "—").replace("_", " ").capitalize() if p else "—"),
        Row("Organization", (p.organization if p else None) or account.organization or "—"),
        Row("Subscribed since", format_date(p.subscribed_since) if p else "—"),
    ]
    if account.spend:
        sp = account.spend
        rows.append(Row("Extra usage", f"On · {sp.used:,.2f} of {sp.limit:,.0f} {sp.currency}"))
    else:
        enabled = p.extra_usage_enabled if p else None
        rows.append(Row("Extra usage", {True: "On", False: "Off", None: "Unknown"}[enabled],
                        "TEXT" if enabled is not None else "FAINT"))
    expiry, severity = format_until(account.login_expires_at, now)
    when = format_date(account.login_expires_at)
    value = when if severity == "unknown" else f"{when} · {expiry.split(' ', 2)[-1]}"
    rows.append(Row("Login expires", value, SEVERITY_TOKENS[severity] if severity != "ok" else "TEXT"))
    return rows


def _cswap_rows(account: Account, note: str, actions: DetailActions, app_level: float) -> list[Row]:
    """What auto-switch does with this account (pause, its own level, its priority), folders and note."""
    c = account.settings
    rows: list[Row] = []
    if c:
        rows.append(Row("Auto-switch", "Paused" if c.disabled else "Included", "AMBER" if c.disabled else "TEXT",
                        "Resume" if c.disabled else "Pause", lambda: actions.toggle_pause(account)))
        level = f"{c.threshold:g}% (this account)" if c.threshold_overridden else f"{app_level:g}% (app setting)"
        rows.append(Row("Switch away at", level, "TEXT", "Edit", lambda: actions.edit_threshold(account)))
        rows.append(Row("Priority", str(c.priority), "TEXT", "Edit", lambda: actions.edit_priority(account)))
        rows.append(Row("Mapped folders", "None" if not c.folders else str(len(c.folders)),
                        "TEXT" if c.folders else "FAINT", "Add", lambda: actions.map_folder(account)))
    rows.append(Row("Note", note or "None", "TEXT" if note else "FAINT", "Edit", lambda: actions.edit_note(account)))
    return rows


def _draw_graph(canvas: tk.Canvas, ui: t.Ui, history: History, x1: float, x2: float, y: float) -> float:
    s, f = ui.s, ui.fonts
    canvas.create_text(x1, y + 8 * s, text="LAST 7 DAYS", anchor="w", fill=t.FAINT, font=f.tiny)
    usable = tuple((label, pts) for label, pts in history if len(pts) >= 2)
    if not usable:
        canvas.create_text(x1, y + 30 * s, text="The graph fills in as the app keeps running.",
                           anchor="w", fill=t.FAINT, font=f.small)
        return y + 46 * s
    lx = x2
    for label, _pts in reversed(usable):
        name = GRAPH_NAMES.get(label, label)
        color = t.color(GRAPH_TOKENS.get(label, "VIOLET"))
        lx -= f.tiny.measure(name)
        canvas.create_text(lx, y + 8 * s, text=name, anchor="w", fill=color, font=f.tiny)
        lx -= 12 * s
    series = tuple((pts, t.color(GRAPH_TOKENS.get(label, "VIOLET"))) for label, pts in usable)
    height = 52 * s
    put(canvas, x1, y + 18 * s, ui.shapes.sparkline(x2 - x1, height, series, t.EDGE, 1.6 * s))
    return y + 18 * s + height + 8 * s


def draw_details(canvas: tk.Canvas, ui: t.Ui, *, account: Account, now: datetime, x1: float,
                 x2: float, y: float, note: str, history: History, actions: DetailActions,
                 app_level: float = 95.0) -> float:
    """Expanded details panel. Returns the y below it. `app_level`: the app's auto-switch level, shown
    for an account that has none of its own."""
    s, f = ui.s, ui.fonts
    rows = _profile_rows(account, now) + _cswap_rows(account, note, actions, app_level)
    folders = account.settings.folders if account.settings else ()
    row_h, pad = 24 * s, 12 * s
    graph_h = (18 + 52 + 8) * s if any(len(p) >= 2 for _l, p in history) else 46 * s
    height = pad * 2 + graph_h + row_h * (len(rows) + len(folders))
    put(canvas, x1, y, ui.shapes.rounded(x2 - x1, height, 10 * s, t.SURFACE_2))
    yy = _draw_graph(canvas, ui, history, x1 + pad, x2 - pad, y + pad) + row_h / 2
    label_x, value_x = x1 + pad, x1 + 118 * s
    for i, row in enumerate(rows):
        right = x2 - pad
        if row.action and row.command:
            bw = f.small.measure(row.action) + 18 * s
            canvas_button(canvas, ui, (right - bw, yy - 10 * s, right, yy + 10 * s), tag=f"detail{i}",
                          label=row.action, fg=t.BLUE, bg=t.SURFACE_3, hover=t.BLUE_SOFT, radius=6 * s,
                          font=f.small, command=row.command)
            right -= bw + 8 * s
        canvas.create_text(label_x, yy, text=row.label, anchor="w", fill=t.FAINT, font=f.small)
        canvas.create_text(value_x, yy, text=t.ellipsize(f.small, row.value, right - value_x),
                           anchor="w", fill=t.color(row.token), font=f.small)
        yy += row_h
    for i, folder in enumerate(folders):
        right = x2 - pad
        bw = f.small.measure("Remove") + 18 * s
        canvas_button(canvas, ui, (right - bw, yy - 10 * s, right, yy + 10 * s), tag=f"unmap{i}", label="Remove",
                      fg=t.MUTED, bg=t.SURFACE_3, hover=t.RED_SOFT, radius=6 * s, font=f.small,
                      command=lambda path=folder: actions.unmap_folder(account, path))
        canvas.create_text(label_x, yy, text=t.ellipsize(f.small, folder, right - bw - 8 * s - label_x),
                           anchor="w", fill=t.MUTED, font=f.small)
        yy += row_h
    return y + height
