"""Settings window: categories on the left, the chosen category's options on the right."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import app_settings as cfg
import monitors
import ui_icons as icons
import ui_theme as t
from cswap_version import is_newer
from system_integration import HOTKEY_BEST_TEXT, HOTKEY_TEXT
from ui_shapes import hold, put
from ui_widgets import MenuItem, PopupMenu, canvas_button, draw_segmented, draw_toggle, hover_bind, reset_canvas
from window_manager import frame_allowance, window_rect

ICON_DOWN = ""
ICON_STAR = ""


@dataclass(frozen=True)
class SettingsState:
    settings: cfg.AppSettings
    autostart: bool
    has_tray: bool
    accounts: tuple[tuple[str, str], ...] = ()     # (email, name) for the main-account choice
    models: tuple[str, ...] = ()                    # model limit names seen in your accounts
    cswap_version: str | None = None
    cswap_latest: str | None = None
    version_checking: bool = False
    upgrading: bool = False
    can_update: bool = True
    app_version: str = ""
    app_latest: str | None = None
    app_checking: bool = False
    app_busy: str = ""                              # "Downloading 40%…" while an app update runs
    app_can_update: bool = False                    # packaged .exe: can replace itself


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    caption: str
    choices: tuple[tuple[object, str], ...] = ()    # fixed choices; none and no `kind` = on/off toggle
    kind: str = ""                                  # "models" | "account" | "cswap" | "app" | "buttons"
    buttons: tuple[tuple[str, str], ...] = ()       # kind "buttons": (label, action key)


LEVELS = tuple((v, f"{v}%") for v in cfg.AUTO_SWITCH_LEVELS)
WEEKLY = tuple((v, "Off" if v == 0 else f"{v}%") for v in cfg.WEEKLY_LEVELS)
QUIET = tuple((v, "Off" if v == "off" else "{:02d}–{:02d}".format(*map(int, v.split("-")))) for v in cfg.QUIET_HOURS)

SECTIONS: tuple[tuple[str, tuple[Option, ...]], ...] = (
    ("Look", (
        Option("theme", "Theme", "System follows Windows", (("system", "System"), ("dark", "Dark"), ("light", "Light"))),
        Option("zoom", "Size", "Text and controls", tuple((z, cfg.ZOOM_LABELS[z]) for z in cfg.ZOOMS)),
        Option("view", "Show", "Use the list button to change it any time",
               (("focus", "Account in use"), ("all", "All accounts"))),
        Option("compact", "Compact list", "One slim row per account"),
        Option("provider", "Accounts to list", "Antigravity needs Antigravity Manager",
               (("all", "All"), ("claude", "Claude"), ("antigravity", "Antigravity"))),
    )),
    ("Windows", (
        Option("autostart", "Start with Windows", "Opens hidden in the tray when you sign in"),
        Option("on_close", "When the window is closed", "Tray: keeps running in the background",
               (("ask", "Ask"), ("tray", "Tray"), ("quit", "Quit"))),
        Option("hotkey_enabled", "Global hotkeys", f"{HOTKEY_TEXT} show or hide · {HOTKEY_BEST_TEXT} switch to best"),
        Option("taskbar_progress", "Usage on the taskbar button", "5-hour usage as a progress bar"),
        Option("tray_number", "Usage number in the tray icon", "Off: just the fox logo"),
        Option("strip", "Account strip", "Shown while the window is in the tray",
               (("off", "Off"), ("taskbar", "Taskbar"), ("top", "Top"))),
        Option("bubble", "Floating bubble", "A small always-on-top usage ring"),
    )),
    ("Alerts", (
        Option("alerts_enabled", "Usage alerts", "High usage, limit resets and expiring logins"),
        Option("alert_threshold", "Alert when usage reaches", "Applies to every limit",
               tuple((v, f"{v}%") for v in cfg.ALERT_THRESHOLDS)),
        Option("quiet_hours", "Quiet hours", "No pop-ups between these hours", QUIET),
    )),
    ("Auto-switch", (
        Option("auto_switch", "Switch accounts automatically", "Moves when the account in use fills up"),
        Option("auto_switch_pct", "Switch at 5-hour usage", "Also the most a target account may have", LEVELS),
        Option("auto_weekly_pct", "Switch at 7-day usage", "Off: only the 5-hour limit counts", WEEKLY),
        Option("main_email", "Main account", "Set it here or from a card menu", kind="account"),
        Option("main_priority", "Use the main account", "Last: only when the others are full",
               (("first", "First"), ("last", "Last"))),
        Option("return_main", "Return to main (First)", "Needed: when the other fills up",
               (("needed", "When needed"), ("reset", "When main resets"))),
        Option("auto_model", "Model you use", "Skips accounts where it is used up", kind="models"),
        Option("auto_leave_unknown", "Leave an unreadable account", "After 10 minutes without a usage reading"),
    )),
    ("Accounts", (
        Option("signin_browser", "Sign in with my default browser", "Off: a link to open in a private window"),
        Option("ag_target", "Antigravity switch changes", "All: the App, IDE, CLI and plugin",
               (("all", "All"), ("app", "App"), ("ide", "IDE"), ("cli", "CLI"))),
        Option("backup", "Back up accounts", "Logins in one file. Keep it private.", kind="buttons",
               buttons=(("Restore…", "restore_accounts"), ("Back up…", "backup_accounts"))),
        Option("history", "Usage history", "Every stored reading as a spreadsheet", kind="buttons",
               buttons=(("Export CSV…", "export_history"),)),
    )),
    ("Updates", (
        Option("app", "FoX Usage Swap", "", kind="app"),
        Option("app_updates", "Look for app updates", "Checks GitHub once a day"),
        Option("cswap", "cswap", "", kind="cswap"),
    )),
)

SECTION_ICONS = (icons.PALETTE, icons.MONITOR, icons.BELL, icons.SWITCH, icons.PEOPLE, icons.DOWNLOAD)
ROW_H, WIDTH, NAV_W, HEAD_H, FOOT_H = 52, 680, 172, 58, 66


def model_choices(models: tuple[str, ...]) -> list[tuple[object, str]]:
    return [("", "Any model"), *((name, name) for name in models)]


def is_update(state: SettingsState) -> bool:
    return is_newer(state.cswap_latest, state.cswap_version)


def version_caption(state: SettingsState) -> str:
    if state.upgrading:
        return "Updating in the console window…"
    if not state.cswap_version:
        return "Checking…" if state.version_checking else "Version unknown"
    if is_update(state):
        return f"{state.cswap_version} installed · {state.cswap_latest} available"
    if state.cswap_latest:
        return f"{state.cswap_version} · up to date"
    return f"{state.cswap_version} installed"


def app_caption(state: SettingsState) -> str:
    if state.app_busy:
        return state.app_busy
    if is_newer(state.app_latest, state.app_version):
        return f"{state.app_version} installed · {state.app_latest} available"
    if state.app_checking:
        return f"{state.app_version} · checking…"
    if state.app_latest:
        return f"{state.app_version} · up to date"
    return f"Version {state.app_version}"


class SettingsDialog(tk.Toplevel):
    def __init__(self, root: tk.Misc, ui: t.Ui, get_state: Callable[[], SettingsState],
                 apply: Callable[[str, object], None], position: tuple[int, int] | None = None,
                 section: int = 0) -> None:
        super().__init__(root)
        self.withdraw()
        self.title(f"{t.APP_NAME} settings")
        self.configure(bg=t.BG)
        self.resizable(False, False)
        self.transient(root)
        self.ui, self.get_state, self.apply = ui, get_state, apply
        self.section = max(0, min(section, len(SECTIONS) - 1))
        s = ui.s
        rows = max(len(options) for _name, options in SECTIONS)
        self.width = int(WIDTH * s)
        self.height = int((HEAD_H + ROW_H * rows + FOOT_H) * s)
        self.canvas = tk.Canvas(self, width=self.width, height=self.height, bg=t.BG, highlightthickness=0)
        self.canvas.pack()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.redraw()
        x, y = position or monitors.place_beside(monitors.list_monitors(), window_rect(root), self.width,
                                                 self.height + frame_allowance(s), gap=int(12 * s))
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        t.style_titlebar(self)
        self.focus_force()

    def _value(self, state: SettingsState, key: str) -> object:
        if key == "autostart":
            return state.autostart
        return getattr(state.settings, key, None)

    def select(self, index: int) -> None:
        self.section = index
        self.redraw()

    def redraw(self) -> None:
        c, s, f, ui = self.canvas, self.ui.s, self.ui.fonts, self.ui
        state = self.get_state()
        reset_canvas(c)
        nav_w = NAV_W * s
        c.create_rectangle(0, 0, nav_w, self.height, fill=t.SIDEBAR, outline="")
        c.create_text(22 * s, 32 * s, text="Settings", anchor="w", fill=t.TEXT, font=f.title)
        for i, (name, _options) in enumerate(SECTIONS):
            y, tag, selected = (HEAD_H + 42 * i) * s, f"nav{i}", i == self.section
            normal = ui.shapes.rounded(nav_w - 24 * s, 34 * s, 9 * s, t.HI_BG if selected else t.SIDEBAR)
            item = put(c, 12 * s, y, normal, tags=(tag,))
            ink = t.HI_TEXT if selected else t.TEXT
            c.create_text(32 * s, y + 17 * s, text=SECTION_ICONS[i], font=f.icon, fill=ink, tags=(tag,))
            c.create_text(50 * s, y + 17 * s, text=name, anchor="w", font=f.strong, fill=ink, tags=(tag,))
            if not selected:
                lit = hold(c, ui.shapes.rounded(nav_w - 24 * s, 34 * s, 9 * s, t.SIDEBAR_HI))
                hover_bind(c, tag, on_enter=lambda it=item, img=lit: c.itemconfigure(it, image=img),
                           on_leave=lambda it=item, img=normal: c.itemconfigure(it, image=img))
                c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, index=i: self.select(index))
        name, options = SECTIONS[self.section]
        left = nav_w + 26 * s
        c.create_text(left, 32 * s, text=name, anchor="w", fill=t.TEXT, font=f.title)
        y = HEAD_H * s
        for option in options:
            self._draw_option(option, state, left, y)
            y += ROW_H * s
        right = self.width - 24 * s
        bw = f.strong.measure("Done") + 44 * s
        canvas_button(c, ui, (right - bw, self.height - 52 * s, right, self.height - 16 * s), tag="done",
                      label="Done", fg=t.BRAND, bg=t.BRAND_SOFT, hover=t.BRAND_HOVER, command=self.destroy)

    def _draw_option(self, option: Option, state: SettingsState, pad: float, y: float) -> None:
        c, s, f, ui = self.canvas, self.ui.s, self.ui.fonts, self.ui
        cy = y + ROW_H * s / 2
        disabled = option.key == "on_close" and not state.has_tray
        c.create_text(pad, cy - 9 * s, text=option.label, anchor="w", fill=t.FAINT if disabled else t.TEXT, font=f.strong)
        caption = "Needs the tray icon (pystray is not installed)" if disabled else option.caption
        value = self._value(state, option.key)
        right = self.width - 24 * s
        if disabled:
            c.create_text(pad, cy + 9 * s, text=caption, anchor="w", fill=t.FAINT, font=f.small)
            return
        if option.kind == "cswap":
            left, caption = self._draw_cswap_row(state, right, cy), version_caption(state)
        elif option.kind == "app":
            left, caption = self._draw_app_row(state, right, cy), app_caption(state)
        elif option.kind == "buttons":
            left = self._draw_buttons(option, right, cy)
        elif option.kind == "account":
            left = self._draw_account_picker(option, state, value, right, cy)
        elif option.kind == "models":
            choices = model_choices(state.models)
            current = value if value in [v for v, _l in choices] else ""
            left = self._segmented(option, choices, current, right, cy)
        elif option.choices:
            left = self._segmented(option, list(option.choices), value, right, cy)
        else:
            draw_toggle(c, ui, right, cy, bool(value), tag=f"toggle-{option.key}",
                        command=lambda k=option.key, v=value: self._change(k, not v))
            left = right - 40 * s
        room = left - pad - 12 * s
        c.create_text(pad, cy + 9 * s, text=t.ellipsize(f.small, caption, room), anchor="w", fill=t.FAINT, font=f.small)

    def _small_button(self, right: float, cy: float, label: str, tag: str, command: Callable[[], None],
                      primary: bool = False, enabled: bool = True) -> float:
        """Button whose right edge is at `right`; returns its left edge."""
        s, f = self.ui.s, self.ui.fonts
        width = f.small.measure(label) + 28 * s
        colors = ({"fg": t.ON_SOLID, "bg": t.BRAND_SOLID, "hover": t.BRAND_SOLID_HOVER} if primary
                  else {"fg": t.TEXT if enabled else t.MUTED})
        canvas_button(self.canvas, self.ui, (right - width, cy - 14 * s, right, cy + 14 * s), tag=tag, label=label,
                      font=f.small, radius=8 * s, command=command if enabled else (lambda: None), **colors)
        return right - width

    def _draw_buttons(self, option: Option, right: float, cy: float) -> float:
        left = right
        for i, (label, key) in enumerate(option.buttons):
            left = self._small_button(left, cy, label, f"btn-{option.key}-{i}", lambda k=key: self._change(k, None))
            left -= 8 * self.ui.s
        return left

    def _draw_cswap_row(self, state: SettingsState, right: float, cy: float) -> float:
        """'Check for updates', plus 'Update' when a newer cswap is out."""
        busy = state.version_checking or state.upgrading
        label = "Updating…" if state.upgrading else "Checking…" if state.version_checking else "Check for updates"
        left = self._small_button(right, cy, label, "check-cswap", lambda: self._change("check_cswap", None),
                                  enabled=not busy)
        if is_update(state) and state.can_update and not state.upgrading:
            left = self._small_button(left - 8 * self.ui.s, cy, f"Update to {state.cswap_latest}", "update-cswap",
                                      lambda: self._change("update_cswap", None), primary=True)
        return left

    def _draw_app_row(self, state: SettingsState, right: float, cy: float) -> float:
        busy = state.app_checking or bool(state.app_busy)
        label = "Working…" if state.app_busy else "Checking…" if state.app_checking else "Check for updates"
        left = self._small_button(right, cy, label, "check-app", lambda: self._change("check_app", None),
                                  enabled=not busy)
        if is_newer(state.app_latest, state.app_version) and not state.app_busy:
            label = f"Update to {state.app_latest}" if state.app_can_update else "Open download page"
            left = self._small_button(left - 8 * self.ui.s, cy, label, "update-app",
                                      lambda: self._change("update_app", None), primary=True)
        return left

    def _segmented(self, option: Option, choices: list[tuple[object, str]], value: object,
                   right: float, cy: float) -> float:
        s, f = self.ui.s, self.ui.fonts
        draw_segmented(self.canvas, self.ui, right, cy, choices, value, tag=f"seg-{option.key}-",
                       command=lambda v, k=option.key: self._change(k, v))
        return right - sum(f.small.measure(label) + 20 * s for _v, label in choices) - 4 * s

    def _draw_account_picker(self, option: Option, state: SettingsState, value: object,
                             right: float, cy: float) -> float:
        s, f = self.ui.s, self.ui.fonts
        names = dict(state.accounts)
        label = names.get(value, "None") if value else "None"
        width = min(190 * s, f.small.measure(label) + 44 * s)
        canvas_button(self.canvas, self.ui, (right - width, cy - 14 * s, right, cy + 14 * s),
                      tag=f"pick-{option.key}", label=t.ellipsize(f.small, label, width - 34 * s), icon=ICON_DOWN,
                      fg=t.TEXT if value else t.MUTED, font=f.small, radius=8 * s,
                      command=lambda: self._open_account_menu(option.key, state, right - width, cy + 16 * s))
        return right - width

    def _open_account_menu(self, key: str, state: SettingsState, x: float, y: float) -> None:
        current = getattr(state.settings, key)
        items = [MenuItem(ICON_STAR, "None", lambda: self._change(key, None), t.BRAND if not current else None)]
        items += [MenuItem(ICON_STAR, name, lambda e=email: self._change(key, e), t.BRAND if email == current else None)
                  for email, name in state.accounts]
        PopupMenu(self, self.ui, items, self.canvas.winfo_rootx() + int(x), self.canvas.winfo_rooty() + int(y))

    def _change(self, key: str, value: object) -> None:
        self.apply(key, value)
        if self.winfo_exists():        # theme / size changes rebuild the whole UI and reopen this window
            self.redraw()
