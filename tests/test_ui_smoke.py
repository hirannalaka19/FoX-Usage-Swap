"""Smoke tests that build real Tk widgets.

They exist because errors inside Tk callbacks are invisible when the app runs
under pythonw (no console): a broken toast once silently stopped every switch.
"""

import json
import queue
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

tk = pytest.importorskip("tkinter")

import app_actions  # noqa: E402
import error_log  # noqa: E402
import ui_theme as t  # noqa: E402
from cswap_actions import SwitchResult  # noqa: E402
from cswap_data import parse_snapshot  # noqa: E402
from ui_card import AccountCard, CardActions  # noqa: E402
from ui_shapes import Shapes  # noqa: E402
from ui_widgets import ConfirmDialog, Field, MenuItem, PopupMenu, Toast  # noqa: E402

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
    yield r
    r.destroy()


def sample_account(**overrides):
    raw = {
        "number": 2, "email": "me@example.com", "alias": "personal", "active": False, "usageStatus": "ok",
        "usageFetchedAt": NOW.isoformat(), "loginExpiresAt": (NOW + timedelta(days=2)).isoformat(),
        "usage": {
            "fiveHour": {"pct": 35, "resetsAt": (NOW + timedelta(hours=2)).isoformat()},
            "sevenDay": {"pct": 93, "resetsAt": (NOW + timedelta(days=4)).isoformat(),
                         "willLastToReset": False, "projectedExhaustionAt": (NOW + timedelta(days=1)).isoformat()},
            "scoped": [{"name": "Fable", "pct": 100, "resetsAt": (NOW + timedelta(days=4)).isoformat()}],
        },
        **overrides,
    }
    return parse_snapshot(json.dumps({"accounts": [raw]})).accounts[0]


def actions():
    return CardActions(copy=lambda _x: None, switch=lambda _a: None, relogin=lambda _a: None,
                       rename=lambda _a: None, toggle_details=lambda _a: None, menu=lambda *_a: None)


def test_toast_show_and_hide(root):
    toast = Toast(root, Shapes(root), t.load_fonts(root), 1.0)
    toast.show("Switching to personal…", "info")
    toast.show("Now using personal", "ok")
    toast.hide()
    assert not root.errors


@pytest.mark.parametrize("expanded", [False, True])
@pytest.mark.parametrize("overrides", [{}, {"active": True}, {"usageStatus": "relogin_required", "usage": None}])
def test_account_card_renders(root, expanded, overrides):
    card = AccountCard(root, sample_account(**overrides), shapes=Shapes(root), fonts=t.load_fonts(root),
                       scale=1.0, width=372, now=NOW, recommended=True, actions=actions(), expanded=expanded)
    assert int(card.cget("height")) > 200


def test_dialog_and_menu_open(root):
    shapes, fonts = Shapes(root), t.load_fonts(root)
    got = []
    dialog = ConfirmDialog(root, shapes, fonts, 1.0, title="Rename", body="Body", confirm="Save",
                           on_confirm=got.append, field=Field("Alias", "old", validate=lambda v: None))
    dialog._confirm()
    assert got == ["old"]
    menu = PopupMenu(root, shapes, fonts, 1.0, [MenuItem("", "Copy", lambda: got.append("copy"))], 10, 10)
    menu.close()
    assert not root.errors


class FakeApp(app_actions.ActionsMixin):
    def __init__(self, r):
        self.root, self.results, self.switching = r, queue.Queue(), False
        self.toast = Toast(r, Shapes(r), t.load_fonts(r), 1.0)


def test_switch_always_reports_back_even_when_cswap_explodes(root, monkeypatch, tmp_path):
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")

    def boom(_number):
        raise ValueError("weird failure")

    monkeypatch.setattr(app_actions, "switch_account", boom)
    app = FakeApp(root)
    app._ask_switch(sample_account())
    kind, (ok, message) = app.results.get(timeout=5)
    assert kind == "switched" and not ok and "weird failure" in message
    assert "weird failure" in (tmp_path / "app.log").read_text(encoding="utf-8")


def test_switch_success_message(root, monkeypatch):
    monkeypatch.setattr(app_actions, "switch_account", lambda n: SwitchResult(True, "ok"))
    app = FakeApp(root)
    app._ask_switch(sample_account())
    kind, (ok, message) = app.results.get(timeout=5)
    assert ok and message.startswith("Now using personal")
    assert not root.errors
