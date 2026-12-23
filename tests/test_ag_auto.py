"""Gemini auto-switch: when Antigravity moves to another account, and the app wiring."""

import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ag_auto  # noqa: E402
import app_antigravity  # noqa: E402
import app_settings as cfg  # noqa: E402
import test_antigravity as agt  # noqa: E402
from antigravity_data import AgState  # noqa: E402
from test_antigravity import NOW, raw_account, state_of  # noqa: E402

ag = agt.ag


def cli_state(*raws, cli="design@example.com"):
    """Only the Antigravity CLI is signed in: the one program FoX can switch."""
    hosts = ag._hosts_for(None, cli, False)
    return AgState(ag.with_hosts(ag.parse_accounts(json.dumps(list(raws))), hosts), hosts, NOW)


def decide(*raws, level=95.0, last=None):
    return ag_auto.decide(cli_state(*raws), NOW, level, last)


# ---------- the decision ----------

def test_no_switch_while_the_account_in_use_has_room():
    assert decide(raw_account("design", five_left=0.5), raw_account("alpha", five_left=0.9)).action == "none"
    assert ag_auto.decide(None, NOW, 95.0, None).action == "none"


def test_switches_to_the_best_account_when_the_5_hour_limit_reaches_the_level():
    d = decide(raw_account("design", five_left=0.04), raw_account("alpha", five_left=0.9),
               raw_account("beta", five_left=0.5))
    assert d.action == "switch" and d.target.email == "alpha@example.com"
    assert d.reason == "design@example.com reached 96% of its 5-hour limit"


def test_a_used_up_week_also_needs_a_switch():
    d = decide(raw_account("design", five_left=0.6, week_left=0.0), raw_account("alpha", five_left=0.9))
    assert d.action == "switch" and "weekly limit" in d.reason


def test_stuck_when_no_other_account_has_room():
    d = decide(raw_account("design", five_left=0.02), raw_account("alpha", five_left=0.03))
    assert d.action == "stuck" and d.target is None and d.key.startswith("design@example.com|ag-auto-stuck|")
    assert decide(raw_account("design", five_left=0.02)).action == "stuck"            # the only account


def test_waits_after_a_switch_before_switching_again():
    raws = (raw_account("design", five_left=0.04), raw_account("alpha", five_left=0.9))
    assert decide(*raws, last=NOW - timedelta(minutes=3)).action == "none"
    assert decide(*raws, last=NOW - ag_auto.COOLDOWN).action == "switch"


def test_a_blocked_or_unread_account_is_left_alone():
    assert decide(raw_account("design", five_left=0.01, disabled=True),
                  raw_account("alpha", five_left=0.9)).action == "none"


def test_the_level_is_the_users_choice():
    raws = (raw_account("design", five_left=0.15), raw_account("alpha", five_left=0.9))
    assert decide(*raws, level=95.0).action == "none" and decide(*raws, level=85.0).action == "switch"


def test_when_the_app_is_in_use_it_says_once_where_to_sign_in_instead_of_switching():
    raws = (raw_account("design", five_left=0.04), raw_account("alpha", five_left=0.9))
    hosts = ag._hosts_for("design@example.com", "design@example.com", True)
    state = AgState(ag.with_hosts(ag.parse_accounts(json.dumps(list(raws))), hosts), hosts, NOW)
    d = ag_auto.decide(state, NOW, 95.0, None)
    assert d.action == "manual" and d.target.email == "alpha@example.com"
    assert d.key.startswith("design@example.com|ag-auto-manual|")


def test_with_the_app_closed_it_switches_the_app():
    raws = (raw_account("design", five_left=0.04), raw_account("alpha", five_left=0.9))
    hosts = ag._hosts_for("design@example.com", None, False)
    state = AgState(ag.with_hosts(ag.parse_accounts(json.dumps(list(raws))), hosts), hosts, NOW)
    d = ag_auto.decide(state, NOW, 95.0, None)
    assert d.action == "switch" and d.target.email == "alpha@example.com"


def test_settings_are_off_at_95_unless_chosen():
    s = cfg.from_dict({})
    assert (s.ag_auto_switch, s.ag_auto_switch_pct) == (False, 95)
    s = cfg.from_dict({"ag_auto_switch": True, "ag_auto_switch_pct": 90})
    assert (s.ag_auto_switch, s.ag_auto_switch_pct) == (True, 90)


# ---------- the app ----------

tk = pytest.importorskip("tkinter")
make_app = agt.make_app


def auto_app(make_app, tmp_path, monkeypatch, on=True, five_left=0.04):
    (tmp_path / "settings.json").write_text(
        json.dumps({"view": "all", "fold_list": False, "ag_auto_switch": on}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.email))   # never the real login
    app = agt.ag_app(make_app, state=cli_state(raw_account("design", five_left=five_left),
                                               raw_account("alpha", five_left=0.9)))
    app.switch_calls = calls
    return app


def test_the_app_switches_antigravity_when_its_account_fills_up(make_app, tmp_path, monkeypatch):
    app = auto_app(make_app, tmp_path, monkeypatch)
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    assert app.switch_calls == ["alpha@example.com"] and app.last_ag_switch_at is not None
    app._run_ag_auto()                                       # within the cooldown: no second switch
    assert app.switch_calls == ["alpha@example.com"] and not app.errors


def test_the_app_notifies_once_when_the_antigravity_app_needs_a_new_sign_in(make_app, tmp_path, monkeypatch):
    (tmp_path / "settings.json").write_text(
        json.dumps({"view": "all", "fold_list": False, "ag_auto_switch": True}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.email))
    app = agt.ag_app(make_app, state=state_of(raw_account("design", five_left=0.04),
                                              raw_account("alpha", five_left=0.9)))
    notes = []
    monkeypatch.setattr(app, "_notify_once", lambda key, text, buttons=(): notes.append((key, text)))
    app._run_ag_auto()
    assert calls == [] and app.last_ag_switch_at is None
    assert len(notes) == 1 and "alpha@example.com has room" in notes[0][1] and "close Antigravity" in notes[0][1]


def test_the_note_does_not_ask_to_close_an_antigravity_that_can_stay_open(make_app, tmp_path, monkeypatch):
    app = auto_app(make_app, tmp_path, monkeypatch, on=False)
    app.antigravity = state_of(raw_account("design", five_left=0.04), raw_account("alpha", five_left=0.9))
    app.settings = app.settings.with_changes(ag_auto_switch=True)
    notes = []
    monkeypatch.setattr(app, "_notify_once", lambda key, text, buttons=(): notes.append(text))
    monkeypatch.setattr(app_antigravity.antigravity_live, "follows_login", lambda: True)
    app._run_ag_auto()
    assert app.switch_calls == []                                  # still your click: its window reloads
    assert len(notes) == 1 and "Switch now?" in notes[0] and "close Antigravity" not in notes[0]


def test_nothing_happens_with_gemini_auto_switch_off(make_app, tmp_path, monkeypatch):
    app = auto_app(make_app, tmp_path, monkeypatch, on=False)
    app._run_ag_auto()
    assert app.switch_calls == [] and app.last_ag_switch_at is None


def test_the_card_shows_and_toggles_gemini_auto_switch(make_app, tmp_path, monkeypatch):
    app = auto_app(make_app, tmp_path, monkeypatch, on=False, five_left=0.5)
    assert "Antigravity design@example.com PRO auto off" in agt.summary_text(app)
    assert app.summary.find_withtag("agauto") and app.summary.find_withtag("agnow")
    app.apply_setting("ag_auto_switch", True)                # what a click on "auto off" runs
    assert app.settings.ag_auto_switch and "Antigravity design@example.com PRO auto at 95%" in agt.summary_text(app)
    assert app.switch_calls == []                            # 50% used: no switch
