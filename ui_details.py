"""Card info row (checked / login expiry / Details toggle) and the details panel."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from datetime import datetime

import ui_theme as t
from cswap_data import Account, format_age, format_date, format_until
from ui_shapes import Shapes
from ui_widgets import canvas_button

ICON_DOWN = ""
ICON_UP = ""
ICON_CLOCK = ""
ICON_KEY = ""

SEVERITY_COLORS = {"ok": t.MUTED, "warn": t.AMBER, "bad": t.RED, "unknown": t.FAINT}


def draw_info_row(canvas: tk.Canvas, shapes: Shapes, fonts: t.Fonts, scale: float, *,
                  account: Account, now: datetime, x1: float, x2: float, y: float,
                  expanded: bool, on_toggle: Callable[[], None]) -> float:
    """'checked 2m ago · login expires in 29 days' + Details toggle. Returns next y."""
    s, f = scale, fonts
    cy = y + 13 * s
    bw = f.small.measure("Details") + 34 * s
    canvas_button(canvas, shapes, f, (x2 - bw, y, x2, y + 26 * s), tag="details",
                  label="Details", icon=ICON_UP if expanded else ICON_DOWN, fg=t.MUTED,
                  bg=t.SURFACE_2, hover=t.SURFACE_3, radius=7 * s, font=f.small, command=on_toggle)
    x = x1
    checked = "never checked" if account.fetched_at is None else f"checked {format_age(account.fetched_at, now)}"
    canvas.create_text(x, cy, text=ICON_CLOCK, anchor="w", fill=t.FAINT, font=f.icon_small)
    x += f.icon_small.measure(ICON_CLOCK) + 5 * s
    canvas.create_text(x, cy, text=checked, anchor="w", fill=t.FAINT, font=f.small)
    x += f.small.measure(checked) + 12 * s
    text, severity = format_until(account.login_expires_at, now)
    short = text.replace("Login expires in ", "login ").replace("Login expires within the hour", "login < 1h")
    room = x2 - bw - 8 * s - x - f.icon_small.measure(ICON_KEY) - 5 * s
    color = SEVERITY_COLORS[severity]
    canvas.create_text(x, cy, text=ICON_KEY, anchor="w", fill=color, font=f.icon_small)
    x += f.icon_small.measure(ICON_KEY) + 5 * s
    canvas.create_text(x, cy, text=t.ellipsize(f.small, short, room), anchor="w", fill=color, font=f.small)
    return y + 26 * s


def _rows(account: Account, now: datetime) -> list[tuple[str, str, str]]:
    """(label, value, color) rows for the details panel."""
    p, c = account.profile, account.settings
    rows: list[tuple[str, str, str]] = []
    rows.append(("Plan", p.plan.label if p and p.plan else "Unknown", t.TEXT))
    rows.append(("Role", (p.role or "—").replace("_", " ").capitalize() if p else "—", t.TEXT))
    rows.append(("Organization", (p.organization if p else None) or account.organization or "—", t.TEXT))
    rows.append(("Subscribed since", format_date(p.subscribed_since) if p else "—", t.TEXT))
    if account.spend:
        sp = account.spend
        rows.append(("Extra usage", f"On · {sp.used:,.2f} of {sp.limit:,.0f} {sp.currency}", t.TEXT))
    else:
        enabled = p.extra_usage_enabled if p else None
        rows.append(("Extra usage", {True: "On", False: "Off", None: "Unknown"}[enabled],
                     t.TEXT if enabled is not None else t.FAINT))
    expiry, severity = format_until(account.login_expires_at, now)
    when = format_date(account.login_expires_at)
    rows.append(("Login expires", when if severity == "unknown" else f"{when} · {expiry.split(' ', 2)[-1]}",
                 SEVERITY_COLORS[severity] if severity != "ok" else t.TEXT))
    if c:
        rows.append(("cswap rotation", "Paused (cswap disable)" if c.disabled else "Included",
                     t.AMBER if c.disabled else t.TEXT))
        rows.append(("Switch away at", f"{c.threshold:.0f}%" + (" (custom)" if c.threshold_overridden else " (default)"), t.TEXT))
        rows.append(("Priority", str(c.priority), t.TEXT))
        rows.append(("Mapped folders", "None" if not c.folders else f"{len(c.folders)}", t.TEXT if c.folders else t.FAINT))
    return rows


def draw_details(canvas: tk.Canvas, shapes: Shapes, fonts: t.Fonts, scale: float, *,
                 account: Account, now: datetime, x1: float, x2: float, y: float) -> float:
    """Expanded details panel. Returns the y below it."""
    s, f = scale, fonts
    rows = _rows(account, now)
    folders = account.settings.folders if account.settings else ()
    row_h, pad = 22 * s, 12 * s
    height = pad * 2 + row_h * (len(rows) + len(folders))
    canvas.create_image(x1, y, image=shapes.rounded(x2 - x1, height, 10 * s, t.SURFACE_2), anchor="nw")
    label_x, value_x = x1 + pad, x1 + 132 * s
    yy = y + pad + row_h / 2
    for label, value, color in rows:
        canvas.create_text(label_x, yy, text=label, anchor="w", fill=t.FAINT, font=f.small)
        canvas.create_text(value_x, yy, text=t.ellipsize(f.small, value, x2 - pad - value_x),
                           anchor="w", fill=color, font=f.small)
        yy += row_h
    for folder in folders:
        canvas.create_text(value_x, yy, text=t.ellipsize(f.small, folder, x2 - pad - value_x),
                           anchor="w", fill=t.MUTED, font=f.small)
        yy += row_h
    return y + height
