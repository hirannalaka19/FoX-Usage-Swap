"""Smoke tests that build real Tk widgets.

They exist because errors inside Tk callbacks are invisible when the app runs
under pythonw (no console): a broken toast once silently stopped every switch.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

tk = pytest.importorskip("tkinter")

import app_settings as cfg  # noqa: E402
import ui_theme as t  # noqa: E402
from cswap_data import describe_problem, parse_snapshot  # noqa: E402
from ui_card import AccountCard, CardActions, CardView  # noqa: E402
from ui_compact import CompactRow  # noqa: E402
from ui_details import DetailActions  # noqa: E402
from ui_settings import SECTIONS, SettingsDialog, SettingsState, app_caption, version_caption  # noqa: E402
from ui_shapes import Shapes  # noqa: E402
from ui_widgets import (  # noqa: E402
    ConfirmDialog, Field, MenuItem, PopupMenu, Toast, Tooltips, canvas_button, draw_segmented, draw_toggle,
)

NOW = datetime.now(timezone.utc)


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    errors = []
    r.report_callback_exception = lambda *exc: errors.append(exc)
    r.errors = errors
    t.set_theme("dark")
    yield r
    t.set_theme("dark")
    r.destroy()


def make_ui(root, zoom=1.0):
    return t.Ui(Shapes(root), t.load_fonts(root, zoom), zoom)


def sample_account(**overrides):
    raw = {
        "number": 2, "email": "me@example.com", "alias": "personal", "active": False, "usageStatus": "ok",
        "usageFetchedAt": NOW.isoformat(), "loginExpiresAt": (NOW + timedelta(days=2)).isoformat(),
        "usage": {
            "fiveHour": {"pct": 35, "resetsAt": (NOW + timedelta(hours=2)).isoformat()},
            "sevenDay": {"pct": 93, "resetsAt": (NOW + timedelta(days=4)).isoformat(),
                         "willLastToReset": False, "projectedExhaustionAt": (NOW + timedelta(days=1)).isoformat()},
            "scoped": [{"name": "Fable", "pct": 100, "resetsAt": (NOW + timedelta(days=4)).isoformat()}],
            "spend": {"used": 3.5, "limit": 50, "pct": 7, "currency": "USD"},
        },
        **overrides,
    }
    return parse_snapshot(json.dumps({"accounts": [raw]})).accounts[0]


def actions(calls=None):
    calls = calls if calls is not None else []
    log = lambda name: (lambda *a: calls.append(name))  # noqa: E731
    details = DetailActions(toggle_pause=log("pause"), edit_threshold=log("threshold"),
                            edit_priority=log("priority"), edit_note=log("note"),
                            map_folder=log("map"), unmap_folder=log("unmap"))
    return CardActions(copy=log("copy"), switch=log("switch"), relogin=log("relogin"), rename=log("rename"),
                       toggle_details=log("details"), menu=log("menu"), details=details,
                       drag_start=log("drag_start"), drag_move=log("drag_move"), drag_end=log("drag_end"))


def card_view(account, **fields):
    defaults = dict(account=account, minute=int(NOW.timestamp() // 60), width=372,
                    problem=describe_problem(account, NOW))
    return CardView(**{**defaults, **fields})


HISTORY = (("5h", ((0.1, 10.0), (0.5, 40.0), (0.9, 35.0))), ("7d", ((0.1, 50.0), (0.9, 93.0))), ("Fable", ()))


def test_toast_show_and_hide(root):
    toast = Toast(root, make_ui(root))
    toast.show("Switching to personal…", "info")
    toast.show("Now using personal", "ok")
    toast.hide()
    toast.destroy()
    assert not root.errors


def detail_texts(root, account, **view):
    from dataclasses import replace
    from cswap_data import CswapSettings
    card = AccountCard(root, make_ui(root), actions())
    settings = view.pop("settings", CswapSettings())
    card.show(CardView(account=replace(account, settings=settings), minute=0, width=372, expanded=True, **view), NOW)
    return [card.itemcget(i, "text") for i in card.find_all() if card.type(i) == "text"]


def test_the_card_says_whose_switch_away_level_counts(root):
    from cswap_data import CswapSettings
    shown = detail_texts(root, sample_account(), app_level=98.0)
    assert "98% (app setting)" in shown and "Priority" in shown and "0" in shown
    own = detail_texts(root, sample_account(), app_level=98.0,
                       settings=CswapSettings(priority=7, threshold=87.5, threshold_overridden=True))
    assert "87.5% (this account)" in own and "7" in own and "98% (app setting)" not in own
    assert not root.errors


LONG_MESSAGE = ("Auto-switch: Antigravity now uses alpha@example.com (design@example.com reached 96% of its "
                "5-hour limit). Antigravity may ask it to sign in once.")


def test_long_text_wraps_at_spaces_and_only_what_is_left_over_is_cut(root):
    font = make_ui(root).fonts.body
    width = font.measure("Auto-switch: Antigravity now uses alpha@example.com")
    lines = t.wrap(font, LONG_MESSAGE, width, 3)
    assert len(lines) == 3 and " ".join(lines) == LONG_MESSAGE and all(font.measure(line) <= width for line in lines)
    assert t.wrap(font, "Now using personal", width, 3) == ["Now using personal"]
    (cut,) = t.wrap(font, LONG_MESSAGE, width, 1)
    assert cut.endswith("…") and font.measure(cut) <= width
    assert t.wrap(font, "", width, 3) == [""]
    assert font.measure(t.wrap(font, "a-very-long-address@example.com", 40, 2)[0]) <= 40     # one long word


def test_a_long_toast_is_taller_and_stays_longer(root, monkeypatch):
    toast = Toast(root, make_ui(root))
    waits = []
    monkeypatch.setattr(root, "after", lambda ms, fn=None: waits.append(ms) or "job")
    monkeypatch.setattr(root, "after_cancel", lambda job: None)
    toast.show("Done", "ok")
    short = int(toast.canvas["height"])
    toast.show(LONG_MESSAGE, "ok")
    texts = [i for i in toast.canvas.find_all() if toast.canvas.type(i) == "text"]
    assert int(toast.canvas["height"]) > short and len(texts) > 2 and waits[1] > waits[0]
    assert not root.errors


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("maker", [AccountCard, CompactRow])
@pytest.mark.parametrize("overrides,fields", [
    ({}, {}),
    ({"active": True}, {"recommended": True, "note": "renews Dec 5"}),
    ({"usageStatus": "relogin_required", "usage": None}, {}),
    ({}, {"expanded": True, "history": HISTORY, "note": "shared seat"}),
    ({"active": True}, {"auto_pct": 95, "main": True}),
    ({"plan": {"label": "Ultra"}, "disabled": True}, {"expanded": True}),
    ({"usage": {}}, {}),
])
def test_account_widgets_render_every_state(root, theme, maker, overrides, fields):
    t.set_theme(theme)
    widget = maker(root, make_ui(root), actions())
    assert widget.show(card_view(sample_account(**overrides), **fields), NOW) is True
    assert int(widget.cget("height")) > 40
    widget.destroy()
    assert not root.errors


def test_card_skips_redraw_for_same_view_and_does_not_leak_handlers(root):
    card = AccountCard(root, make_ui(root), actions())
    account = sample_account()
    assert card.show(card_view(account), NOW) is True
    assert card.show(card_view(account), NOW) is False          # identical view: nothing redrawn
    baseline = None
    for minute in range(40):                                     # 40 redraws in place
        card.show(card_view(account, minute=minute), NOW)
        card.cancel_timers()
        count = len(card._tclCommands or ())
        baseline = count if baseline is None else baseline
    assert count == baseline                                     # handlers are replaced, not piled up
    card.destroy()


def test_ring_animation_runs_to_the_end(root):
    card = AccountCard(root, make_ui(root), actions())
    card.show(card_view(sample_account()), NOW)
    assert card._timers                                          # rings animate from 0 on first draw
    for _ in range(60):
        root.update()
        root.after(25)
        if not card._timers:
            break
    assert not card._timers and not root.errors
    card.destroy()


def test_dialog_menu_and_controls(root):
    ui = make_ui(root)
    got = []
    dialog = ConfirmDialog(root, ui, title="Rename", body="Body", confirm="Save", on_confirm=got.append,
                           field=Field("Alias", "old", validate=lambda v: "bad" if v == "x" else None))
    dialog.entry.delete(0, "end")
    dialog.entry.insert(0, "x")
    dialog._confirm()
    assert got == [] and dialog.winfo_exists()                   # invalid value keeps the dialog open
    dialog.entry.delete(0, "end")
    dialog.entry.insert(0, "new")
    dialog._confirm()
    assert got == ["new"]
    menu = PopupMenu(root, ui, [MenuItem("", "Copy", lambda: got.append("copy")),
                                MenuItem("", "Remove", lambda: None, t.RED)], 10, 10)
    menu._run(lambda: got.append("ran"))
    assert got[-1] == "ran" and not menu.winfo_exists()
    canvas = tk.Canvas(root)
    canvas_button(canvas, ui, (0, 0, 80, 30), tag="b", label="Go", icon="", tip="Tip", command=lambda: None)
    draw_toggle(canvas, ui, 200, 20, True, tag="tg", command=lambda: None)
    draw_segmented(canvas, ui, 300, 60, [(1, "One"), (2, "Two")], 2, tag="seg", command=lambda v: None)
    assert not root.errors


def test_tooltip_shows_and_hides(root):
    tips = Tooltips(root, make_ui(root))
    tips.schedule("Refresh now")
    tips._show("Refresh now")
    assert tips._win is not None
    tips.hide()
    assert tips._win is None and tips._job is None and not root.errors


def test_settings_dialog_applies_changes(root):
    changes = []
    state = {"settings": cfg.AppSettings()}

    def apply(key, value):
        changes.append((key, value))
        if key != "autostart":
            state["settings"] = state["settings"].with_changes(**{key: value})

    dialog = SettingsDialog(root, make_ui(root),
                            lambda: SettingsState(state["settings"], autostart=False, has_tray=True), apply)
    dialog._change("compact", True)
    dialog._change("alert_threshold", 95)
    dialog._change("autostart", True)
    assert changes == [("compact", True), ("alert_threshold", 95), ("autostart", True)]
    assert state["settings"].compact is True
    dialog.destroy()
    assert not root.errors


def test_settings_dialog_draws_every_section_and_runs_actions(root):
    calls = []
    state = SettingsState(cfg.AppSettings(), autostart=False, has_tray=True, accounts=(("a@example.com", "work"),),
                          models=("Fable",), cswap_version="1.4.0", app_version="1.1.0",
                          app_latest="1.2.0", app_can_update=True)
    dialog = SettingsDialog(root, make_ui(root), lambda: state, lambda key, value: calls.append(key), section=5)
    for index in range(len(SECTIONS)):
        dialog.select(index)
        assert dialog.section == index
    assert app_caption(state) == "1.1.0 installed · 1.2.0 available"
    assert version_caption(state) == "1.4.0 installed · update it yourself: uv tool upgrade claude-swap"
    assert app_caption(SettingsState(cfg.AppSettings(), False, True, app_version="1.1.0",
                                     app_busy="Downloading the update… 40%")) == "Downloading the update… 40%"
    dialog._change("backup_accounts", None)
    assert calls == ["backup_accounts"]
    dialog.destroy()
    assert not root.errors


def test_light_and_dark_palettes_have_the_same_tokens():
    assert set(t.DARK) == set(t.LIGHT)
    t.set_theme("light")
    assert t.BG == t.LIGHT["BG"] and t.plan_colors("max")[0] == t.LIGHT["GOLD"]
    t.set_theme("dark")
    assert t.BG == t.DARK["BG"]
    with pytest.raises(AttributeError):
        t.NOT_A_COLOR
