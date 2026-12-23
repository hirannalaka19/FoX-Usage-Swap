"""Tests for the 5-hour auto-switch rule and how the app carries it out."""

import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import app_actions  # noqa: E402
import app_settings as cfg  # noqa: E402
import auto_rule  # noqa: E402
import error_log  # noqa: E402
from auto_rule import Policy  # noqa: E402
from cswap_actions import SwitchResult  # noqa: E402
from cswap_data import CswapSettings, parse_snapshot  # noqa: E402

NOW = datetime.now(timezone.utc)
P95 = Policy(level=95)


def acct(number, name, *, active=False, status="ok", five=10.0, seven=20.0, fable=None,
         five_reset=timedelta(hours=2)):
    usage = {"fiveHour": {"pct": five, "resetsAt": (NOW + five_reset).isoformat()},
             "sevenDay": {"pct": seven, "resetsAt": (NOW + timedelta(days=3)).isoformat()}}
    if fable is not None:
        usage["scoped"] = [{"name": "Fable", "pct": fable, "resetsAt": (NOW + timedelta(days=3)).isoformat()}]
    raw = {"number": number, "email": f"{name}@example.com", "alias": name, "active": active,
           "usageStatus": status, "loginExpiresAt": (NOW + timedelta(days=20 + number / 100)).isoformat(),
           "usageFetchedAt": (NOW - timedelta(minutes=1)).isoformat()}
    if status == "ok":
        raw["usage"] = usage
    else:
        raw.update(usage=None, lastGoodUsage=usage, lastGoodFetchedAt=(NOW - timedelta(hours=3)).isoformat())
    return raw


def snap(*accounts):
    return parse_snapshot(json.dumps({"schemaVersion": 1, "accounts": list(accounts)}))


def main(name, **extra):
    return Policy(level=95, main_email=f"{name}@example.com", **extra)


def names(decision):
    return (decision.action, decision.target.name if decision.target else None, decision.reason)


# ---------- basic rule (no main account) ----------

def test_switches_to_the_account_with_most_room_when_level_is_reached():
    s = snap(acct(2, "work", active=True, five=96), acct(3, "half", five=50, seven=50), acct(4, "fresh", five=5, seven=10))
    d = auto_rule.decide(s, NOW, P95, None)
    assert (d.action, d.source.name, d.target.name, round(d.pct), d.reason) == ("switch", "work", "fresh", 96, "limit")


def test_no_switch_below_the_level():
    s = snap(acct(2, "work", active=True, five=94), acct(3, "fresh", five=5))
    assert auto_rule.decide(s, NOW, P95, None).action == "none"
    assert auto_rule.decide(s, NOW, Policy(level=90), None).action == "switch"


def test_reset_window_counts_as_empty():
    s = snap(acct(2, "work", active=True, five=100, five_reset=timedelta(minutes=-2)), acct(3, "fresh", five=5))
    assert auto_rule.decide(s, NOW, P95, None).action == "none"


def test_cooldown_after_any_switch():
    s = snap(acct(2, "work", active=True, five=97), acct(3, "fresh", five=5))
    assert auto_rule.decide(s, NOW, P95, NOW - timedelta(minutes=1)).action == "wait"
    assert auto_rule.decide(s, NOW, P95, NOW - auto_rule.COOLDOWN - timedelta(seconds=1)).action == "switch"


@pytest.mark.parametrize("other", [
    acct(3, "alsofull", five=96),                                  # above the level itself
    acct(3, "weekout", five=5, seven=100),                         # 7-day limit used up
    acct(3, "expired", five=5, status="relogin_required"),         # cannot be switched to
    acct(3, "unknown", five=5, status="unavailable"),              # no fresh reading
])
def test_stuck_when_no_account_qualifies(other):
    d = auto_rule.decide(snap(acct(2, "work", active=True, five=97), other), NOW, P95, None)
    assert d.action == "stuck" and d.source.name == "work"
    assert "no other account has room" in auto_rule.stuck_message(d, P95)


def test_paused_accounts_are_skipped():
    s = snap(acct(2, "work", active=True, five=97), acct(3, "paused", five=1), acct(4, "ok", five=40))
    paused = replace(s.accounts[1], settings=CswapSettings(disabled=True))
    s = replace(s, accounts=(s.accounts[0], paused, s.accounts[2]))
    assert auto_rule.decide(s, NOW, P95, None).target.name == "ok"


def test_unknown_usage_on_the_account_in_use_never_switches():
    s = snap(acct(2, "work", active=True, status="unavailable", five=99), acct(3, "fresh", five=5))
    assert auto_rule.decide(s, NOW, P95, None).action == "unknown"


def test_leave_unknown_switches_after_ten_minutes_without_a_reading():
    stuck = acct(2, "work", active=True, status="unavailable", five=99)          # last reading 3 hours ago
    s = snap(stuck, acct(3, "fresh", five=5))
    leave = Policy(level=95, leave_unknown=True)
    d = auto_rule.decide(s, NOW, leave, None)
    assert names(d) == ("switch", "fresh", "unknown")
    assert "work's usage could not be read" in auto_rule.switch_message(d, leave)
    recent = {**stuck, "lastGoodFetchedAt": (NOW - timedelta(minutes=2)).isoformat()}
    assert auto_rule.decide(snap(recent, acct(3, "fresh", five=5)), NOW, leave, None).action == "unknown"
    assert auto_rule.decide(snap(stuck, acct(3, "full", five=99)), NOW, leave, None).action == "unknown"


def test_weekly_level_moves_before_the_week_runs_out():
    s = snap(acct(2, "work", active=True, five=10, seven=96), acct(3, "fresh", five=5, seven=5))
    weekly = Policy(level=95, weekly_level=95)
    d = auto_rule.decide(s, NOW, weekly, None)
    assert names(d) == ("switch", "fresh", "weekly")
    assert "96% of its 7-day limit" in auto_rule.switch_message(d, weekly)
    assert auto_rule.decide(s, NOW, Policy(level=95, weekly_level=0), None).action == "none"     # off
    assert auto_rule.decide(s, NOW, P95, None).action == "none"                                  # default: at 100%


def test_weekly_limit_counts_for_targets_and_for_being_stuck():
    s = snap(acct(2, "work", active=True, five=97), acct(3, "weekfull", five=5, seven=100),
             acct(4, "fine", five=40, seven=50))
    assert names(auto_rule.decide(s, NOW, P95, None)) == ("switch", "fine", "limit")
    alone = snap(acct(2, "work", active=True, five=10, seven=100), acct(3, "weekfull", five=5, seven=100))
    d = auto_rule.decide(alone, NOW, P95, None)
    assert (d.action, d.reason) == ("stuck", "weekly") and "7-day limit" in auto_rule.stuck_message(d, P95)


def test_no_active_account():
    assert auto_rule.decide(snap(acct(3, "a")), NOW, P95, None).action == "none"


# ---------- main account used FIRST ----------

def test_first_main_full_goes_to_best_other():
    s = snap(acct(7, "primary", active=True, five=96), acct(2, "personal", five=30), acct(5, "spare", five=5))
    d = auto_rule.decide(s, NOW, main("primary"), None)
    assert names(d) == ("switch", "spare", "limit")


def test_first_other_full_returns_to_main_when_it_has_room():
    s = snap(acct(7, "primary", five=20), acct(2, "personal", active=True, five=96), acct(5, "spare", five=5))
    d = auto_rule.decide(s, NOW, main("primary"), None)
    assert names(d) == ("switch", "primary", "limit")
    assert auto_rule.switch_message(d, main("primary")).startswith("Back on main account primary")


def test_first_other_full_and_main_still_full_goes_to_next_other():
    s = snap(acct(7, "primary", five=97), acct(2, "personal", active=True, five=96), acct(5, "spare", five=5))
    assert names(auto_rule.decide(s, NOW, main("primary"), None)) == ("switch", "spare", "limit")


def test_first_needed_mode_stays_on_other_until_it_fills():
    s = snap(acct(7, "primary", five=0), acct(5, "spare", active=True, five=50))
    assert auto_rule.decide(s, NOW, main("primary"), None).action == "none"


def test_first_reset_mode_returns_as_soon_as_main_has_clear_room():
    policy = main("primary", return_when="reset")
    s = snap(acct(7, "primary", five=10), acct(5, "spare", active=True, five=50))
    assert names(auto_rule.decide(s, NOW, policy, None)) == ("switch", "primary", "main_back")
    nearly = snap(acct(7, "primary", five=80), acct(5, "spare", active=True, five=50))     # within the margin
    assert auto_rule.decide(nearly, NOW, policy, None).action == "none"
    assert auto_rule.decide(s, NOW, policy, NOW - timedelta(seconds=30)).action == "wait"


# ---------- main account used LAST ----------

def test_last_leaves_main_as_soon_as_another_account_has_room():
    policy = main("primary", priority="last")
    s = snap(acct(7, "primary", active=True, five=30), acct(2, "personal", five=96), acct(5, "spare", five=0))
    d = auto_rule.decide(s, NOW, policy, None)
    assert names(d) == ("switch", "spare", "save_main")
    assert auto_rule.switch_message(d, policy) == "Auto-switched to spare to save main account primary."


def test_last_stays_on_main_while_every_other_account_is_full():
    policy = main("primary", priority="last")
    s = snap(acct(7, "primary", active=True, five=30), acct(2, "personal", five=96), acct(5, "spare", five=80))
    assert auto_rule.decide(s, NOW, policy, None).action == "none"    # spare is under 95 but not clearly free


def test_last_other_full_prefers_another_other_over_main():
    policy = main("primary", priority="last")
    s = snap(acct(7, "primary", five=0), acct(2, "personal", active=True, five=96), acct(5, "spare", five=40))
    assert names(auto_rule.decide(s, NOW, policy, None)) == ("switch", "spare", "limit")


def test_last_falls_back_to_main_when_no_other_has_room():
    policy = main("primary", priority="last")
    s = snap(acct(7, "primary", five=10), acct(2, "personal", active=True, five=96), acct(5, "spare", five=99))
    d = auto_rule.decide(s, NOW, policy, None)
    assert names(d) == ("switch", "primary", "limit")
    assert auto_rule.switch_message(d, policy).startswith("Back on main account primary")


def test_last_main_full_and_others_full_is_stuck():
    policy = main("primary", priority="last")
    s = snap(acct(7, "primary", active=True, five=97), acct(5, "spare", five=99))
    assert auto_rule.decide(s, NOW, policy, None).action == "stuck"


def test_unknown_main_email_behaves_like_no_main():
    s = snap(acct(2, "work", active=True, five=96), acct(3, "fresh", five=5))
    assert names(auto_rule.decide(s, NOW, main("nobody", priority="last"), None)) == ("switch", "fresh", "limit")


# ---------- the model you use ----------

def test_accounts_with_the_model_used_up_are_skipped():
    policy = Policy(level=95, model="Fable")
    s = snap(acct(2, "work", active=True, five=96), acct(3, "noFable", five=0, fable=100), acct(4, "ok", five=50))
    assert auto_rule.decide(s, NOW, policy, None).target.name == "ok"


def test_accounts_without_a_model_limit_still_count():
    policy = Policy(level=95, model="Fable")
    s = snap(acct(7, "primary", active=True, five=96, fable=60), acct(5, "spare", five=5))
    assert auto_rule.decide(s, NOW, policy, None).target.name == "spare"


def test_model_used_up_on_the_account_in_use_triggers_a_switch():
    policy = Policy(level=95, model="Fable")
    s = snap(acct(7, "primary", active=True, five=20, fable=100), acct(5, "spare", five=5))
    d = auto_rule.decide(s, NOW, policy, None)
    assert names(d) == ("switch", "spare", "model")
    assert "Fable limit is used up" in auto_rule.switch_message(d, policy)
    assert auto_rule.decide(s, NOW, P95, None).action == "none"       # "any model": Fable is ignored


def test_model_names_come_from_the_accounts():
    s = snap(acct(7, "primary", fable=10), acct(5, "spare"))
    assert auto_rule.model_names(s.accounts) == ("Fable",)


# ---------- an account's own level and priority (set on its card) ----------

def with_settings(snapshot, **by_name):
    """The snapshot with per-account settings: with_settings(s, work=CswapSettings(...))."""
    return replace(snapshot, accounts=tuple(
        replace(a, settings=by_name[a.name]) if a.name in by_name else a for a in snapshot.accounts))


def own_level(percent):
    return CswapSettings(threshold=percent, threshold_overridden=True)


def test_an_accounts_own_level_decides_when_it_is_left():
    s = snap(acct(2, "work", active=True, five=82), acct(3, "fresh", five=5))
    assert auto_rule.decide(s, NOW, P95, None).action == "none"                    # the app's 95%
    early = with_settings(s, work=own_level(80.0))
    d = auto_rule.decide(early, NOW, P95, None)
    assert names(d) == ("switch", "fresh", "limit") and round(d.pct) == 82
    late = with_settings(snap(acct(2, "work", active=True, five=96), acct(3, "fresh", five=5)), work=own_level(99.0))
    assert auto_rule.decide(late, NOW, P95, None).action == "none"                 # its own 99% counts, not 95%


def test_an_account_past_its_own_level_is_not_chosen():
    s = snap(acct(2, "work", active=True, five=97), acct(3, "careful", five=60), acct(4, "busy", five=70))
    assert auto_rule.decide(s, NOW, P95, None).target.name == "careful"
    limited = with_settings(s, careful=own_level(50.0))
    assert auto_rule.decide(limited, NOW, P95, None).target.name == "busy"


def test_a_level_that_was_not_set_for_the_account_is_ignored():
    # 90 is only the default the account tool reports for every account: the app's level counts.
    s = with_settings(snap(acct(2, "work", active=True, five=92), acct(3, "fresh", five=5)),
                      work=CswapSettings(threshold=90.0, threshold_overridden=False))
    assert auto_rule.decide(s, NOW, P95, None).action == "none"
    assert auto_rule.level_for(s.accounts[0], P95) == 95 and auto_rule.level_for(snap(acct(2, "x")).accounts[0], P95) == 95


def test_the_highest_priority_with_room_is_used_first():
    s = snap(acct(2, "work", active=True, five=97), acct(3, "roomy", five=5), acct(4, "preferred", five=60))
    assert auto_rule.decide(s, NOW, P95, None).target.name == "roomy"              # no priorities: most room
    ranked = with_settings(s, preferred=CswapSettings(priority=10))
    assert auto_rule.decide(ranked, NOW, P95, None).target.name == "preferred"
    full = with_settings(snap(acct(2, "work", active=True, five=97), acct(3, "roomy", five=5),
                              acct(4, "preferred", five=96)), preferred=CswapSettings(priority=10))
    assert auto_rule.decide(full, NOW, P95, None).target.name == "roomy"           # priority never beats "full"


def test_equal_priorities_go_by_room():
    s = with_settings(snap(acct(2, "work", active=True, five=97), acct(3, "half", five=50), acct(4, "fresh", five=5)),
                      half=CswapSettings(priority=5), fresh=CswapSettings(priority=5))
    assert auto_rule.decide(s, NOW, P95, None).target.name == "fresh"


def test_the_main_account_still_comes_first_whatever_the_priorities():
    s = with_settings(snap(acct(2, "other", active=True, five=97), acct(3, "primary", five=20), acct(4, "ranked", five=5)),
                      ranked=CswapSettings(priority=900))
    assert auto_rule.decide(s, NOW, main("primary"), None).target.name == "primary"


def test_an_early_move_needs_clear_room_below_the_targets_own_level():
    # Main is used last: leave it for another account only when that one is well below ITS level.
    s = snap(acct(2, "primary", active=True, five=10), acct(3, "spare", five=65))
    policy = main("primary", priority="last")
    assert names(auto_rule.decide(s, NOW, policy, None)) == ("switch", "spare", "save_main")
    assert auto_rule.decide(with_settings(s, spare=own_level(80.0)), NOW, policy, None).action == "none"


def test_levels_read_without_a_trailing_zero():
    assert (auto_rule.level_text(95.0), auto_rule.level_text(87.5)) == ("95%", "87.5%")


# ---------- settings ----------

def test_cycle_key_changes_with_the_window():
    a = snap(acct(2, "work", five=97)).accounts[0]
    b = snap(acct(2, "work", five=97, five_reset=timedelta(hours=4))).accounts[0]
    assert auto_rule.cycle_key(a) != auto_rule.cycle_key(b) and auto_rule.cycle_key(a).startswith("work@")


def test_settings_are_validated_and_saved(tmp_path):
    good = cfg.from_dict({"auto_switch_pct": 98, "main_email": "Primary@Example.com", "auto_model": "Fable",
                          "return_main": "reset", "main_priority": "last"})
    assert (good.auto_switch_pct, good.main_email, good.auto_model, good.return_main, good.main_priority) == \
        (98, "primary@example.com", "Fable", "reset", "last")
    bad = cfg.from_dict({"auto_switch_pct": 42, "main_email": "nope", "auto_model": "<script>",
                         "return_main": "x", "main_priority": 3})
    assert (bad.auto_switch_pct, bad.main_email, bad.auto_model, bad.return_main, bad.main_priority) == \
        (95, None, "", "needed", "first")
    assert cfg.AUTO_SWITCH_LEVELS == auto_rule.LEVELS and cfg.MAIN_PRIORITIES == auto_rule.PRIORITIES
    assert cfg.RETURN_MAIN == auto_rule.RETURN_WHEN
    path = tmp_path / "s.json"
    cfg.save(good, path)
    assert cfg.load(path) == good


# ---------- the app carrying it out ----------

tk = pytest.importorskip("tkinter")


@pytest.fixture
def make_app(tmp_path, monkeypatch):
    from app_window import FoxUsageSwapApp, Services
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")
    created = []

    def build(*accounts, **settings):
        try:
            root = tk.Tk()
        except tk.TclError:
            pytest.skip("no display")
        root.withdraw()
        cfg.save(cfg.AppSettings(**{"auto_switch": True, **settings}), tmp_path / "settings.json")
        data = {"snap": snap(*accounts)}
        app = FoxUsageSwapApp(root, Services(load=lambda: data["snap"], settings_path=tmp_path / "settings.json",
                                         history_path=tmp_path / "h.jsonl", tray=False, system_features=False))
        app.data, app.notified = data, []
        monkeypatch.setattr(app, "_notify", lambda message, buttons=(): app.notified.append(message) or True)
        created.append(app)
        return app

    yield build
    for app in created:
        if not app.closing:
            app.quit()


def pump(app, until, seconds=5.0):
    deadline = time.time() + seconds
    while not until() and time.time() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert until(), "condition never became true"


def switched_to(monkeypatch):
    calls = []
    monkeypatch.setattr(app_actions, "switch_account", lambda n: calls.append(n) or SwitchResult(True, "ok"))
    return calls


def toast_text(app):
    c = app.toast.canvas
    return " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")


def test_app_switches_once_when_the_account_in_use_passes_the_level(make_app, monkeypatch):
    calls = switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=97), acct(3, "fresh", five=5, seven=5))
    pump(app, lambda: calls == [3] and not app.switching)
    assert app.expected_active == 3 and any("Auto-switched to fresh" in m for m in app.notified)
    app._handle_result("snapshot", app.data["snap"])            # same numbers again: cooldown holds it
    assert calls == [3]


def test_app_does_nothing_when_auto_switch_is_off(make_app, monkeypatch):
    calls = switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=99), acct(3, "fresh", five=5), auto_switch=False)
    pump(app, lambda: app.snapshot is not None)
    app.root.update()
    assert calls == [] and app.status.startswith("Updated")


def test_turning_it_on_acts_at_once_and_uses_the_chosen_level(make_app, monkeypatch):
    calls = switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=91), acct(3, "fresh", five=5), auto_switch=False,
                   auto_switch_pct=90)
    pump(app, lambda: app.snapshot is not None)
    assert calls == []
    app.apply_setting("auto_switch", True)
    pump(app, lambda: calls == [3])
    assert app._auto_policy().level == 90


def test_main_last_mode_from_settings_and_card_menu(make_app, monkeypatch):
    calls = switched_to(monkeypatch)
    app = make_app(acct(7, "primary", active=True, five=30), acct(5, "spare", five=0))
    pump(app, lambda: app.snapshot is not None)
    assert calls == []                                            # no main account set yet
    app._set_main(app._account_by_number(7).email)                # as "Make main account" in the menu does
    assert app.rows[7].view.main and app.settings.main_email == "primary@example.com"
    app.apply_setting("main_priority", "last")
    pump(app, lambda: calls == [5] and not app.switching)           # saves primary: moves to spare at once
    assert any("to save main account primary" in m for m in app.notified)


def test_settings_window_lists_main_account_and_models(make_app, monkeypatch):
    switched_to(monkeypatch)
    app = make_app(acct(7, "primary", active=True, five=30, fable=40), acct(5, "spare", five=0))
    pump(app, lambda: app.snapshot is not None)
    state = app.settings_state()
    assert ("primary@example.com", "primary") in state.accounts and state.models == ("Fable",)
    app.open_settings()
    dialog = app.settings_dialog
    dialog._change("main_email", "primary@example.com")
    dialog._change("auto_model", "Fable")
    dialog._open_account_menu("main_email", app.settings_state(), 10, 10)
    app.root.update()
    assert app.settings.main_email == "primary@example.com" and app.settings.auto_model == "Fable"
    dialog.destroy()


def test_stuck_and_unknown_notices_are_given_once(make_app, monkeypatch):
    calls = switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=97), acct(3, "full", five=99))
    pump(app, lambda: app.notified)
    app._handle_result("snapshot", app.data["snap"])
    assert len([m for m in app.notified if "no other account has room" in m]) == 1 and calls == []
    app.data["snap"] = snap(acct(2, "work", active=True, status="unavailable", five=97), acct(3, "fresh", five=5))
    app._handle_result("snapshot", app.data["snap"])
    app._handle_result("snapshot", app.data["snap"])
    assert len([m for m in app.notified if "can't see" in m]) == 1 and calls == []


def test_in_use_card_and_summary_show_the_level(make_app, monkeypatch):
    switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=40), acct(3, "other", five=5), auto_switch_pct=98, view="all")
    pump(app, lambda: app.snapshot is not None)
    assert app.rows[2].view.auto_pct == 98 and app.rows[3].view.auto_pct is None
    texts = [app.summary.itemcget(i, "text") for i in app.summary.find_all() if app.summary.type(i) == "text"]
    assert "On · 98% of 5h" in texts
    app.apply_setting("auto_switch", False)
    assert app.rows[2].view.auto_pct is None


def test_the_card_in_use_shows_its_own_level(make_app, monkeypatch):
    switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=40), acct(3, "other", five=5), auto_switch_pct=98, view="all")
    pump(app, lambda: app.snapshot is not None)
    app.data["snap"] = with_settings(app.data["snap"], work=own_level(87.5))
    app._handle_result("snapshot", app.data["snap"])
    assert app.rows[2].view.auto_pct == 87.5 and app.rows[2].view.app_level == 98
    texts = [app.summary.itemcget(i, "text") for i in app.summary.find_all() if app.summary.type(i) == "text"]
    assert "On · 87.5% of 5h" in texts
    card = app.rows[2]
    assert "In use · auto-switch at 87.5% of 5-hour" in [card.itemcget(i, "text") for i in card.find_all()
                                                        if card.type(i) == "text"]


def test_manual_switch_is_not_announced_twice(make_app, monkeypatch):
    switched_to(monkeypatch)
    app = make_app(acct(2, "work", active=True, five=10), acct(3, "other", five=5), auto_switch=False)
    pump(app, lambda: app.snapshot is not None)
    app._switch_now(app._account_by_number(3))
    pump(app, lambda: not app.switching)
    app._handle_result("snapshot", snap(acct(2, "work", five=10), acct(3, "other", active=True, five=5)))
    assert "Now using other." not in app.notified                   # the app's own switch: no second notice
    app._handle_result("snapshot", snap(acct(2, "work", active=True, five=10), acct(3, "other", five=5)))
    assert any(m == "Now using work." for m in app.notified)       # switched elsewhere: announced
