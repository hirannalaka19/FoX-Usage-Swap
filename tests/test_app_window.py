"""Tests that build the whole main window with fake data and drive it."""

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

tk = pytest.importorskip("tkinter")

import app_actions  # noqa: E402
import error_log  # noqa: E402
import ui_theme as t  # noqa: E402
from app_window import FoxUsageSwapApp, Services  # noqa: E402
from cswap_actions import SwitchResult  # noqa: E402
from cswap_data import parse_snapshot  # noqa: E402
from ui_card import AccountCard  # noqa: E402
from ui_compact import CompactRow  # noqa: E402
from ui_widgets import ConfirmDialog  # noqa: E402

NOW = datetime.now(timezone.utc)


def iso(delta):
    return (NOW + delta).isoformat()


def acct(number, name, *, active=False, status="ok", five=10.0, seven=20.0, expiry_days=None):
    expiry_days = 20 + number / 100 if expiry_days is None else expiry_days
    usage = {"fiveHour": {"pct": five, "resetsAt": iso(timedelta(hours=2))},
             "sevenDay": {"pct": seven, "resetsAt": iso(timedelta(days=3))}}
    raw = {"number": number, "email": f"{name}@example.com", "alias": name, "active": active,
           "usageStatus": status, "loginExpiresAt": iso(timedelta(days=expiry_days)),
           "usageFetchedAt": iso(timedelta(minutes=-1))}
    if status == "ok":
        raw["usage"] = usage
    else:
        raw.update(usage=None, lastGoodUsage=usage, lastGoodFetchedAt=iso(timedelta(hours=-15)))
    return raw


def snapshot(*accounts):
    return parse_snapshot(json.dumps({"schemaVersion": 1, "accounts": list(accounts)}))


HEALTHY = (acct(2, "personal", active=True, five=40), acct(3, "work", five=5, seven=5),
           acct(4, "team", five=95, seven=60))


@pytest.fixture
def make_app(tmp_path, monkeypatch):
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")
    created = []

    def build(*accounts, view="all", **services_extra):
        try:
            root = tk.Tk()
        except tk.TclError:
            pytest.skip("no display")
        root.withdraw()
        data = {"snap": snapshot(*(accounts or HEALTHY))}
        settings_file = tmp_path / "settings.json"
        if not settings_file.exists():                 # most tests look at the whole list
            settings_file.write_text(json.dumps({"view": view, "fold_list": False}), encoding="utf-8")
        services = Services(load=lambda: data["snap"], settings_path=settings_file,
                            history_path=tmp_path / "history.jsonl", tray=False, system_features=False,
                            **services_extra)
        app = FoxUsageSwapApp(root, services)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        app.errors, app.data = errors, data
        deadline = time.time() + 5
        while app.snapshot is None and time.time() < deadline:
            root.update()
            time.sleep(0.01)
        assert app.snapshot is not None, "first snapshot never arrived"
        created.append(app)
        return app

    yield build
    for app in created:
        if not app.closing:
            app.quit()
    t.set_theme("dark")


def dialogs(app):
    return [w for w in app.root.winfo_children() if isinstance(w, ConfirmDialog)]


def close_dialogs(app):
    for dialog in dialogs(app):
        dialog.grab_release()
        dialog.destroy()


def toast_text(app):
    c = app.toast.canvas
    return " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")


def test_window_renders_one_card_per_account(make_app):
    app = make_app()
    assert [a.name for a in app.shown] == ["personal", "work", "team"]      # active first by default
    assert all(isinstance(w, AccountCard) for w in app.rows.values()) and len(app.rows) == 3
    assert app.status.startswith("Updated") and not app.errors


def test_cards_are_reused_between_renders(make_app):
    app = make_app()
    before = dict(app.rows)
    app._render()
    app._handle_result("snapshot", app.data["snap"])
    assert app.rows == before and not app.errors


def test_compact_mode_swaps_widgets_and_back(make_app):
    app = make_app()
    app.apply_setting("compact", True)
    assert all(isinstance(w, CompactRow) for w in app.rows.values())
    app.apply_setting("compact", False)
    assert all(isinstance(w, AccountCard) for w in app.rows.values()) and not app.errors


def test_search_and_sort(make_app):
    app = make_app()
    app.query = "wor"
    app._render()
    assert [a.name for a in app.shown] == ["work"]
    app.query = "zzz"
    app._render()
    assert app.shown == [] and app.message.winfo_manager() == "grid"
    app.query = ""
    app.apply_setting("sort", "room")                             # the account in use stays on top
    assert [a.name for a in app.shown] == ["personal", "work", "team"]
    app.apply_setting("sort", "name")
    assert [a.name for a in app.shown] == ["personal", "team", "work"]
    app.query = "t"                                               # searching: plain sorted matches
    app._render()
    assert [a.name for a in app.shown] == ["team"] and not app.errors


def test_reorder_by_menu_and_by_drag(make_app, monkeypatch):
    app = make_app()
    team = app._account_by_number(4)
    app._move_to_top(team)
    assert app.settings.order[0] == "team@example.com"
    assert [a.name for a in app.shown] == ["personal", "team", "work"]      # in use first, then my order
    event = tk.Event()
    event.x_root = event.y_root = 0
    monkeypatch.setattr(app, "_drop_slot", lambda _e: 3)                     # dropped after the last card
    app._drag_start(team, event)
    app._drag_move(event)
    app._drag_end(event)
    assert [a.name for a in app.shown] == ["personal", "work", "team"]
    assert app.settings.sort == "custom" and app.drag is None and not app.errors


@pytest.mark.parametrize("flag,chats", [("1", "open chats follow on their next message"),
                                        (None, "an open chat asks once which account to use")])
def test_the_switch_message_says_what_open_chats_do(make_app, monkeypatch, flag, chats):
    if flag:
        monkeypatch.setenv("CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG", flag)      # Claude Code's own switch
    app = make_app()
    monkeypatch.setattr(app_actions, "switch_account", lambda n: SwitchResult(True, "ok"))
    app._ask_switch(app._account_by_number(3))
    kind, (ok, message) = app.results.get(timeout=5)
    assert ok and message == f"Now using work · {chats}"
    app._handle_result(kind, (ok, message))
    assert not app.errors


def test_switch_reports_result_and_guards(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app_actions, "switch_account", lambda n: SwitchResult(True, "ok"))
    app._ask_switch(app._account_by_number(2))
    assert "already using personal" in toast_text(app) and not app.switching
    app._ask_switch(app._account_by_number(3))
    kind, (ok, message) = app.results.get(timeout=5)
    assert kind == "switched" and ok and message.startswith("Now using work")
    app._handle_result(kind, (ok, message))
    assert not app.switching and not app.errors


def test_expired_account_cannot_be_switched_to(make_app):
    app = make_app(acct(2, "personal", active=True), acct(3, "dead", status="relogin_required"))
    app._ask_switch(app._account_by_number(3))
    assert not app.switching
    assert [d.title() for d in dialogs(app)] and "Re-login" in dialogs(app)[0].canvas.itemcget(1, "text")
    close_dialogs(app)


def test_relogin_all_notice_appears_for_two_or_more(make_app):
    app = make_app(acct(2, "personal", active=True), acct(3, "soon", expiry_days=3),
                   acct(4, "dead", status="relogin_required"))
    assert [a.name for a in app._logins_needing_attention()] == ["soon", "dead"]
    assert any(n.action == "Re-login all" for n in app._notices())


def test_alerts_fire_once_and_are_remembered(make_app):
    app = make_app(acct(2, "personal", active=True, five=100), acct(3, "work", five=5, seven=5))
    assert any("personal@example.com|out|5h" in key for key in app.settings.notified)
    remembered = app.settings.notified
    app._handle_result("snapshot", app.data["snap"])
    assert app.settings.notified == remembered and not app.errors


def test_notes_details_and_history(make_app):
    app = make_app()
    work = app._account_by_number(3)
    app._save_note(work, "renews on the 5th")
    assert app.rows[3].view.note == "renews on the 5th"
    app._toggle_details(work)
    view = app.rows[3].view
    assert view.expanded and [label for label, _pts in view.history] == ["5h", "7d"]
    assert (app.services.history_path).exists() and not app.errors


def test_theme_and_size_changes_rebuild_cleanly(make_app):
    app = make_app()
    width = app.win_w
    app.apply_setting("theme", "light")
    assert t.theme_name() == "light" and len(app.rows) == 3
    app.apply_setting("zoom", 1.3)
    assert app.win_w > width and len(app.rows) == 3
    app.open_settings()
    app.settings_dialog._change("compact", True)
    assert app.settings.compact and app.settings_dialog.winfo_exists()
    app.settings_dialog._change("zoom", 1.0)                      # rebuild reopens the settings window
    assert app.settings_dialog.winfo_exists() and app.win_w == width
    app.settings_dialog.destroy()
    assert not app.errors


def test_settings_survive_restart(make_app):
    app = make_app()
    app.apply_setting("sort", "name")
    app.toggle_pin()
    app.quit()
    again = make_app()
    assert again.settings.sort == "name" and again.pinned is True


def test_cswap_failure_shows_message_card(tmp_path, monkeypatch):
    from cswap_data import CswapError
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()

    def boom():
        raise CswapError("cswap was not found")

    app = FoxUsageSwapApp(root, Services(load=boom, settings_path=tmp_path / "s.json",
                                     history_path=tmp_path / "h.jsonl", tray=False, system_features=False))
    deadline = time.time() + 5
    while app.loading and time.time() < deadline:
        root.update()
        time.sleep(0.01)
    assert app.status == "Could not read the accounts" and app.snapshot is None
    shown = " ".join(app.message.itemcget(i, "text") for i in app.message.find_all()
                     if app.message.type(i) == "text")
    assert "The accounts could not be read" in shown and "cswap was not found" in shown
    app.quit()


# ---------- actions behind dialogs ----------

class FakeProc:
    """Stands in for a sign-in console window."""

    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode


def confirm(app, text=None):
    dialog = dialogs(app)[-1]
    if text is not None:
        dialog.entry.delete(0, "end")
        dialog.entry.insert(0, text)
    dialog._confirm()
    return dialog


def next_result(app):
    """Handle queued results until the next action result (refreshes arrive in between)."""
    while True:
        kind, payload = app.results.get(timeout=5)
        app._handle_result(kind, payload)
        if kind in ("action", "switched"):
            return payload


def record(calls, name, result=None):
    return lambda *args, **kwargs: calls.append((name, *args)) or (result or SwitchResult(True, f"{name} ok"))


def test_cswap_setting_dialogs_call_the_right_commands(make_app, monkeypatch):
    app = make_app()
    calls = []
    monkeypatch.setattr(app_actions.tools, "set_threshold", record(calls, "threshold"))
    monkeypatch.setattr(app_actions.tools, "set_priority", record(calls, "priority"))
    monkeypatch.setattr(app_actions.tools, "set_paused", record(calls, "paused"))
    monkeypatch.setattr(app_actions, "set_alias", record(calls, "alias"))
    monkeypatch.setattr(app_actions, "remove_account", record(calls, "remove"))
    work = app._account_by_number(3)
    app._ask_threshold(work)
    assert confirm(app, "39").winfo_exists()                       # out of range: dialog stays open
    confirm(app, "85")
    next_result(app)
    app._ask_threshold(work)
    confirm(app, "")
    next_result(app)
    app._ask_priority(work)
    confirm(app, "7")
    next_result(app)
    app._toggle_pause(work)
    next_result(app)
    app._ask_rename(work)
    assert confirm(app, "personal").winfo_exists()                 # alias already used by another account
    confirm(app, "Office")
    next_result(app)
    app._ask_remove(work)
    confirm(app)
    assert next_result(app) == (True, "Removed work")
    assert calls == [("threshold", 3, 85.0), ("threshold", 3, None), ("priority", 3, 7), ("paused", 3, True),
                     ("alias", 3, "Office"), ("remove", 3)]
    assert not app.errors


def test_note_dialog_and_terminal(make_app, monkeypatch):
    app = make_app(acct(2, "personal", active=True), acct(3, "dead", status="relogin_required"))
    opened = []
    monkeypatch.setattr(app_actions.tools, "open_terminal_as", lambda a: opened.append(a.name))
    app._ask_note(app._account_by_number(2))
    confirm(app, "owner: me")
    assert app.settings.note_for("personal@example.com") == "owner: me"
    app._open_terminal(app._account_by_number(2))
    app._open_terminal(app._account_by_number(3))                  # expired login: refused
    assert opened == ["personal"] and "Re-login dead first" in toast_text(app)
    app._open_menu(app._account_by_number(3), 50, 50)
    app.root.update()
    assert not app.errors


def test_relogin_queue_runs_each_login_and_never_switches(make_app, monkeypatch):
    app = make_app(acct(2, "personal", active=True), acct(3, "soon", expiry_days=3),
                   acct(4, "dead", status="relogin_required"))
    started, procs, switched = [], [], []

    def fake_start(account, browser=False):
        started.append(account.name)
        procs.append(FakeProc())
        return procs[-1]

    monkeypatch.setattr(app_actions, "start_relogin", fake_start)
    monkeypatch.setattr(app_actions, "switch_account", lambda n: switched.append(n) or SwitchResult(True, "ok"))
    app._ask_relogin_all()
    confirm(app)
    assert started == ["soon"]
    procs[0].returncode = 0
    app._poll_login()
    assert started == ["soon", "dead"]
    procs[1].returncode = 0
    app._poll_login()
    assert switched == [] and app.login_queue == [] and not app.errors   # cswap login keeps the active account


def test_add_account_and_single_relogin(make_app, monkeypatch):
    app = make_app()
    started = []
    monkeypatch.setattr(app_actions, "start_add_account",
                        lambda alias, browser=False: started.append(("add", alias, browser)) or FakeProc())
    monkeypatch.setattr(app_actions, "start_relogin",
                        lambda a, browser=False: started.append(("relogin", a.name, browser)) or FakeProc())
    app._ask_add_account()
    confirm(app, "New-One")
    app.login_proc = None
    app._ask_relogin(app._account_by_number(3))
    assert "private browser window" in dialogs(app)[-1].canvas.itemcget(2, "text")
    confirm(app)
    app.login_proc = None
    app.apply_setting("signin_browser", True)                      # sign in with the default browser instead
    app._ask_relogin(app._account_by_number(3))
    assert "default browser" in dialogs(app)[-1].canvas.itemcget(2, "text")
    confirm(app)
    assert started == [("add", "New-One", False), ("relogin", "work", False), ("relogin", "work", True)]
    assert not app.errors


def test_sign_in_is_refused_when_cswap_is_too_old(make_app, monkeypatch):
    app = make_app()
    started = []
    monkeypatch.setattr(app_actions, "start_relogin", lambda a, browser=False: started.append(a.name) or FakeProc())
    app.cswap_version = "1.3.9"
    app._ask_relogin(app._account_by_number(3))
    assert started == [] and not dialogs(app) and "needs claude-swap 1.4.0 or newer" in toast_text(app)
    app.chrome_keys.pop("notices", None)
    assert any(not n.action and "too old" in n.text for n in app._notices())


def test_tray_commands_and_settings_toggles(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app_actions, "switch_account", lambda n: SwitchResult(True, "ok"))
    app._handle_tray(("pin",))
    assert app.pinned
    app._handle_tray(("best",))
    assert next_result(app)[1].startswith("Now using work")
    app._handle_tray(("settings",))
    assert app.settings_dialog.winfo_exists()
    app.settings_dialog.destroy()
    app._handle_tray(("refresh",))
    app.apply_setting("alerts_enabled", False)
    app.apply_setting("on_close", "tray")
    assert not app.settings.alerts_enabled and app.settings.on_close == "tray"
    app._on_close()                                                # no tray: closing quits
    assert app.closing and not app.errors


def test_reference_cycles_are_collected_on_the_tk_thread(make_app, monkeypatch):
    import gc
    import threading
    app = make_app()
    threads = []
    monkeypatch.setattr(gc, "collect", lambda *a: threads.append(threading.current_thread()))
    monkeypatch.setattr(gc, "isenabled", lambda: False)        # as in the app: automatic collection off
    app._collect_garbage()
    assert threads == [threading.main_thread()]
    monkeypatch.setattr(gc, "isenabled", lambda: True)
    app._collect_garbage()
    assert len(threads) == 1                                    # nothing to do while Python collects itself


def test_quit_in_the_real_app_ends_the_process_without_tearing_tk_down(make_app):
    left = []
    app = make_app(leave=lambda: left.append(app.services.settings_path.exists()))
    app.quit()
    assert left == [True]                                          # settings were written before leaving
    assert app.closing and app.root.winfo_exists() and app.root.state() == "withdrawn"
    app.root.destroy()                                             # the test cleans up what the process exit would
