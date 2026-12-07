"""Tests for the newer parts of the window: focus view, shortcuts, folders, backup,
bubble, taskbar strip, closing, quiet hours, notification links and the app's own update."""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

tk = pytest.importorskip("tkinter")

import app_actions  # noqa: E402
import app_updates  # noqa: E402
import test_app_window as base  # noqa: E402
import toasts  # noqa: E402
import ui_plan  # noqa: E402
import ui_theme as t  # noqa: E402
from cswap_actions import SwitchResult  # noqa: E402
from cswap_data import Plan  # noqa: E402
from self_update import Release, UpdateError  # noqa: E402
from tray import TrayState  # noqa: E402
from ui_card import AccountCard  # noqa: E402
from ui_widgets import PopupMenu  # noqa: E402
from version import APP_VERSION  # noqa: E402

make_app = base.make_app            # the same window fixture as the main window tests
acct, dialogs, close_dialogs, toast_text, confirm = base.acct, base.dialogs, base.close_dialogs, base.toast_text, base.confirm

NEW = Release(version="9.9.9", tag="v9.9.9", url="https://github.com/example/app/releases/download/v9.9.9/app.exe",
              size=42 * 1024 * 1024, sha256="ab" * 32, page="https://github.com/example/app/releases/tag/v9.9.9",
              notes="")
SAME = Release(version=APP_VERSION, tag=f"v{APP_VERSION}", url=NEW.url, size=NEW.size, sha256=None, page=NEW.page, notes="")


def pump(app, until, seconds=5.0):
    deadline = time.time() + seconds
    while not until() and time.time() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert until(), "condition never became true"


def dialog_text(dialog):
    c = dialog.canvas
    return " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")


def record(calls, name):
    return lambda *args, **kwargs: calls.append((name, *args)) or SwitchResult(True, f"{name} ok")


def fake_switch(monkeypatch):
    """Stands in for `cswap switch`; returns the list of account numbers asked for."""
    calls = []
    monkeypatch.setattr(app_actions, "switch_account", lambda number: calls.append(number) or SwitchResult(True, "ok"))
    return calls


def settle(app):
    """Wait for the update check the app starts by itself."""
    pump(app, lambda: not app.app_checking)


def capture_notifications(app, monkeypatch, quiet=False):
    sent = []
    monkeypatch.setattr(app, "_quiet_now", lambda: quiet)
    monkeypatch.setattr(app, "_notify", lambda message, buttons=(): (not quiet) and (sent.append((message, buttons)) or True))
    return sent


# ---------- focus view ----------

def test_focus_view_shows_the_account_in_use_and_a_bar_for_the_rest(make_app):
    app = make_app(view="focus")
    assert [a.name for a in app.shown] == ["personal"] and len(app.rows) == 1
    assert app.overview.winfo_manager() == "grid" and app._focus_mode()
    app._toggle_view()
    assert app.settings.view == "all" and [a.name for a in app.shown][0] == "personal" and len(app.shown) == 3
    app.root.event_generate("<Control-l>")
    app._toggle_view()
    assert app.settings.view in ("focus", "all") and not app.errors


def test_searching_leaves_the_focus_view(make_app):
    app = make_app(view="focus")
    app.query = "work"
    app._render()
    assert [a.name for a in app.shown] == ["work"] and not app._focus_mode()
    app.query = ""
    app._render()
    assert [a.name for a in app.shown] == ["personal"]


def test_one_account_needs_no_overview(make_app):
    app = make_app(acct(2, "only", active=True), view="focus")
    assert [a.name for a in app.shown] == ["only"] and not app._has_overview()
    assert app.overview.winfo_manager() == ""


def test_overview_click_and_ctrl_number_switch(make_app, monkeypatch):
    app = make_app(view="focus")
    calls = fake_switch(monkeypatch)
    app._pick_from_overview(3)
    assert base.next_result(app)[0] is True and calls == [3]
    app._switch_by_index(2)                                        # Ctrl+3: third account in your order
    assert base.next_result(app)[0] is True and calls == [3, 4]
    app._switch_by_index(8)                                        # Ctrl+9 with three accounts: nothing
    app._switch_by_index(0)                                        # Ctrl+1: already in use
    assert calls == [3, 4] and "already using personal" in toast_text(app)


def test_the_real_cswap_is_out_of_reach(make_app):
    app = make_app()
    app._pick_from_overview(3)                                     # no fake here: must fail, never run cswap
    ok, message = base.next_result(app)
    assert ok is False and "must not run the real cswap" in message


def test_skeleton_shows_until_the_first_reading(make_app):
    app = make_app()
    app._show_skeleton()
    assert app.skeleton.winfo_manager() == "grid" and app.cell_count == 1
    app._render()
    assert app.skeleton.winfo_manager() == "" and all(isinstance(w, AccountCard) for w in app.rows.values())


# ---------- folders, backup, history export ----------

def test_folder_mapping_goes_through_cswap(make_app, monkeypatch, tmp_path):
    app = make_app()
    calls = []
    monkeypatch.setattr(app_actions.tools, "map_folder", record(calls, "map"))
    monkeypatch.setattr(app_actions.tools, "unmap_folder", record(calls, "unmap"))
    monkeypatch.setattr(app_actions, "pick_folder", lambda _root, _title: str(tmp_path))
    work = app._account_by_number(3)
    app._ask_map_folder(work)
    assert base.next_result(app) == (True, "map ok") and calls == [("map", 3, str(tmp_path))]
    app._unmap_folder(work, str(tmp_path))
    assert base.next_result(app) == (True, "unmap ok") and calls[-1] == ("unmap", str(tmp_path))
    monkeypatch.setattr(app_actions, "pick_folder", lambda _root, _title: "")      # cancelled
    app._ask_map_folder(work)
    assert len(calls) == 2


def test_backup_warns_first_and_restore_asks_first(make_app, monkeypatch, tmp_path):
    app = make_app()
    calls = []
    backup = str(tmp_path / "accounts.json")
    monkeypatch.setattr(app_actions.tools, "export_accounts", record(calls, "export"))
    monkeypatch.setattr(app_actions.tools, "import_accounts", record(calls, "import"))
    monkeypatch.setattr(app_actions, "pick_save_file", lambda *_args: backup)
    monkeypatch.setattr(app_actions, "pick_open_file", lambda *_args: backup)
    app._ask_backup()
    assert "never share or upload it" in dialog_text(dialogs(app)[-1]) and calls == []
    confirm(app)
    assert base.next_result(app) == (True, "export ok") and calls == [("export", backup)]
    app._ask_restore()
    assert "accounts.json" in dialog_text(dialogs(app)[-1]) and len(calls) == 1
    confirm(app)
    assert base.next_result(app) == (True, "import ok") and calls[-1] == ("import", backup)
    monkeypatch.setattr(app_actions, "pick_open_file", lambda *_args: "")          # cancelled: no question
    before = len(dialogs(app))
    app._ask_restore()
    assert len(dialogs(app)) == before


def test_history_export_writes_a_csv(make_app, monkeypatch, tmp_path):
    app = make_app()
    out = tmp_path / "usage.csv"
    monkeypatch.setattr(app_actions, "pick_save_file", lambda *_args: str(out))
    app._export_history()
    rows = out.read_text(encoding="utf-8").splitlines()
    assert rows[0] == "time_utc,account,limit,percent_used" and len(rows) > 1
    assert f"Saved {len(rows) - 1} readings to usage.csv" in toast_text(app)
    monkeypatch.setattr(app_actions, "pick_save_file", lambda *_args: str(tmp_path / "missing" / "x.csv"))
    app._export_history()
    assert "Could not save the file" in toast_text(app)


# ---------- bubble, tray number, taskbar ----------

def test_bubble_shows_the_gating_limit_and_remembers_its_place(make_app):
    app = make_app()
    app._set_bubble(True)
    assert app.settings.bubble and (app.bubble.view.pct, app.bubble.view.label, app.bubble.view.name) == (40.0, "5h", "personal")
    app._bubble_moved(2700, 55)
    assert (app.settings.bubble_x, app.settings.bubble_y) == (2700, 55)
    app.apply_setting("theme", "light")
    assert app.bubble is not None and app.bubble.view.theme == "light"          # rebuilt with the new look
    app.apply_setting("theme", "dark")
    app.bubble.on_close()
    assert app.bubble is None and app.settings.bubble is False


def test_gauge_is_blank_when_the_account_in_use_cannot_be_read(make_app):
    app = make_app(acct(2, "personal", active=True, status="unavailable", five=40), acct(3, "work"))
    app._set_bubble(True)
    assert app.bubble.view.pct is None and app.bubble.view.name == "personal"


class FakeTray:
    def __init__(self):
        self.states, self.messages = [], []

    def update(self, state):
        self.states.append(state)

    def notify(self, message, title=""):
        self.messages.append(message)

    def stop(self):
        pass


def test_tray_shows_the_logo_unless_the_number_is_asked_for(make_app):
    app = make_app()
    app.tray, app.has_tray = FakeTray(), True
    app._update_tray()
    state = app.tray.states[-1]
    assert isinstance(state, TrayState) and (state.number, state.status, state.best) == (None, "ok", "work")
    assert "personal" in state.tooltip and [a.number for a in state.accounts] == [2, 3, 4]
    app.apply_setting("tray_number", True)                          # the logo is the default; the number is a choice
    assert app.tray.states[-1].number == "40"


# ---------- the account on the second monitor's taskbar ----------

def test_strip_shows_the_account_in_use_and_its_limits(make_app):
    app = make_app()
    assert app.strip is None and not app._surface_open()            # off until it is asked for
    app._set_strip("taskbar")
    view = app.strip.view
    assert app.settings.strip == "taskbar" and app._surface_open() and not app.strip.top
    assert (view.name, view.pct, view.note) == ("personal", 40.0, "")
    assert [(p.label, p.value, p.status) for p in view.parts][0] == ("5h", "40%", "ok")
    app.data["snap"] = base.snapshot(acct(2, "personal", five=40), acct(3, "work", active=True, five=96))
    app.refresh()
    pump(app, lambda: app.strip.view.name == "work")                # follows a switch
    assert app.strip.view.pct == 96.0 and app.strip.view.parts[0].status == "bad"
    app._strip_moved(420)
    assert app.settings.strip_gap == 420
    old = app.strip
    app.apply_setting("zoom", 1.15)
    assert app.strip is not old and not old.winfo_exists() and app.strip.gap == 420      # rebuilt at the new size
    assert app.strip.view.name == "work"
    app.apply_setting("strip", "top")                               # moved to the top of the screen
    assert app.strip.top and app.strip.spot == "top" and app.settings.strip_gap is None
    assert app.strip.view.name == "work" and app.strip.rect()[1] == app.strip.area[1]
    assert app.strip.rect()[2] == app.strip.area[2]                 # in the very corner
    app.apply_setting("strip", "off")
    assert app.strip is None and app.settings.strip == "off" and not app.errors


def test_strip_names_the_plan_of_the_account_in_use(make_app):
    ultra = {**acct(2, "personal", active=True, five=40), "plan": {"label": "Max 20x"}}      # as cswap reports it
    app = make_app(ultra, acct(3, "work", five=5))
    app._set_strip("top")
    assert (app.strip.view.name, app.strip.view.plan) == ("personal", "Ultra")
    canvas = app.strip.canvas
    texts = [canvas.itemcget(i, "text").strip() for i in canvas.find_all() if canvas.type(i) == "text"]
    assert texts.index("ULTRA") == texts.index("VSCode") + 1        # right after the program
    assert texts.index("personal@example.com") == texts.index("ULTRA") + 1          # the email below
    app.data["snap"] = base.snapshot(acct(2, "personal", five=40), acct(3, "work", active=True, five=5))
    app.refresh()
    pump(app, lambda: app.strip.view.name == "work")
    assert app.strip.view.plan == ""                                # a plan cswap does not report is left out


def test_strip_says_why_there_are_no_numbers(make_app):
    app = make_app(acct(2, "personal", active=True, status="unavailable", five=40), acct(3, "work"))
    app._set_strip("taskbar")
    assert (app.strip.view.name, app.strip.view.pct, app.strip.view.note) == ("personal", None, "usage not readable")
    app.data["snap"] = base.snapshot(acct(2, "a", five=10), acct(3, "b", five=20))
    app.refresh()
    pump(app, lambda: app.strip.view.note == "no account in use")
    assert app.strip.view.name == t.APP_NAME and app.strip.view.parts == ()


def test_clicking_the_strip_brings_the_window_back(make_app):
    app = make_app()
    app._set_strip("taskbar")
    app.root.withdraw()
    app.strip.on_click()
    assert app._window_visible()
    app.strip.on_click()                                            # already open: it stays open
    assert app._window_visible()
    app.strip.on_menu(100, 100)
    menu = [w for w in app.root.winfo_children() if isinstance(w, PopupMenu)][-1]
    labels = [item.text for item in menu.items]
    assert labels[0].startswith("Open") and "Switch to best (work)" in labels and labels[-1] == "Hide this strip"
    menu.close()
    assert not app.errors


def test_the_strip_stands_in_for_the_window_while_it_is_in_the_tray(make_app):
    app = make_app()
    app.tray, app.has_tray = FakeTray(), True
    app._set_strip("top")
    assert app.strip.wanted and app.strip.state() != "withdrawn"    # the window is hidden: the strip shows
    app.strip.on_click()
    assert app._window_visible() and not app.strip.wanted and app.strip.state() == "withdrawn"     # never both
    app.apply_setting("on_close", "tray")
    app._on_close()
    assert not app._window_visible() and app.strip.wanted and app.strip.state() != "withdrawn"
    app.root.deiconify()                                            # shown some other way (tray, hotkey)
    pump(app, lambda: not app.strip.wanted)
    assert app.strip.state() == "withdrawn"
    app.root.iconify()                                              # minimized counts as away
    pump(app, lambda: app.strip.wanted)
    app.root.deiconify()
    pump(app, lambda: not app.strip.wanted)
    app._set_strip("taskbar")                                       # opened while the window is on screen
    assert not app.strip.wanted and app.strip.state() == "withdrawn" and not app.errors


def test_the_strip_covers_nothing_but_the_taskbar(make_app):
    app = make_app()
    for place in ("top", "taskbar"):
        app._set_strip(place)
        on_bar = app.strip.spot == "bar"                            # "dock" where the taskbar cannot be drawn on
        assert bool(app.strip.attributes("-topmost")) == on_bar     # elsewhere it lies behind other windows


# ---------- closing the window ----------

def test_closing_asks_whether_to_stay_in_the_tray_or_quit(make_app):
    app = make_app()
    app.tray, app.has_tray = FakeTray(), True
    app.root.deiconify()
    app._on_close()
    text = dialog_text(dialogs(app)[-1])
    assert "Close" in text and "Go to the tray" in text and "Quit" in text and app._window_visible()
    close_dialogs(app)                                              # Escape: nothing happens
    assert app._window_visible() and not app.closing
    app._on_close()
    confirm(app)                                                    # "Go to the tray"
    assert not app._window_visible() and not app.closing and app.tray.messages == []
    app.root.deiconify()
    app._on_close()
    dialogs(app)[-1]._other(app.quit)                               # "Quit"
    assert app.closing


def test_closing_follows_the_setting_without_asking(make_app):
    app = make_app()
    app.tray, app.has_tray = FakeTray(), True
    app.apply_setting("on_close", "tray")
    app.root.deiconify()
    app._on_close()
    assert not app._window_visible() and dialogs(app) == [] and not app.closing
    assert len(app.tray.messages) == 1                              # told once where it went
    app.root.deiconify()
    app._on_close()
    assert len(app.tray.messages) == 1
    app.apply_setting("on_close", "quit")
    app.root.deiconify()
    app._on_close()
    assert app.closing


def test_the_close_question_names_the_strip_when_the_account_is_shown_there(make_app):
    app = make_app()
    app.tray, app.has_tray = FakeTray(), True
    app._on_close()
    assert "fox icon" in dialog_text(dialogs(app)[-1])
    close_dialogs(app)
    app._set_strip("taskbar")
    app._on_close()
    assert "in its strip" in dialog_text(dialogs(app)[-1])
    close_dialogs(app)


class FakeTaskbar:
    def __init__(self):
        self.shown, self.resets = [], 0

    def show(self, _hwnd, pct, status):
        self.shown.append((pct, status))

    def reset(self):
        self.resets += 1


def test_taskbar_progress_follows_the_setting(make_app):
    app = make_app()
    app.taskbar = FakeTaskbar()
    app.show_window()
    app._render()
    assert app.taskbar.shown[-1] == (40.0, "ok") and app.taskbar.resets == 1
    app.apply_setting("taskbar_progress", False)
    assert app.taskbar.shown[-1] == (None, "none")
    app.root.withdraw()


# ---------- quiet hours ----------

def test_quiet_hours_hold_notifications_back_until_later(make_app, monkeypatch):
    app = make_app()
    app.tray, app.has_tray = FakeTray(), True
    monkeypatch.setattr(app, "_quiet_now", lambda: True)
    assert app._notify("hello") is False and app.tray.messages == []
    app._notify_once("key-1", "said once")
    assert "key-1" not in app.settings.notified                     # not marked as said
    monkeypatch.setattr(app, "_quiet_now", lambda: False)
    app._notify_once("key-1", "said once")
    app._notify_once("key-1", "said once")
    assert app.tray.messages == ["said once"] and "key-1" in app.settings.notified


def test_usage_alerts_wait_for_quiet_hours_to_end(make_app, monkeypatch):
    app = make_app(acct(2, "personal", active=True, five=10), acct(3, "work"))
    app.tray, app.has_tray = FakeTray(), True
    monkeypatch.setattr(app, "_quiet_now", lambda: True)
    app.data["snap"] = base.snapshot(acct(2, "personal", active=True, five=99), acct(3, "work"))
    app.refresh()
    pump(app, lambda: max(w.pct for w in app._active_account().windows) == 99)
    assert app.tray.messages == []
    monkeypatch.setattr(app, "_quiet_now", lambda: False)
    app.refresh()
    pump(app, lambda: app.tray.messages != [])
    assert "personal" in app.tray.messages[0]


def test_a_result_during_quiet_hours_waits_in_the_window(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app, "_quiet_now", lambda: True)
    app._report("Switched to work", True)                         # window hidden, pop-ups silenced
    assert "Switched to work" in toast_text(app)


def test_alert_buttons_offer_a_switch_only_without_auto_switch(make_app):
    app = make_app()
    app.settings = app.settings.with_changes(auto_switch=False)
    assert [b.link for b in app._alert_buttons(True)] == [f"foxusageswap://best?k={app.link_key}", "foxusageswap://show"]
    assert [b.label for b in app._alert_buttons(False)] == ["Open"]
    app.settings = app.settings.with_changes(auto_switch=True)
    assert [b.label for b in app._alert_buttons(True)] == ["Open"]


# ---------- requests from a second copy or a notification button ----------

def test_links_from_notification_buttons_are_carried_out(make_app, monkeypatch):
    app = make_app()
    calls = fake_switch(monkeypatch)
    app.handle_request(toasts.link("switch", 3, key=app.link_key))  # the app's own button: no question
    assert base.next_result(app)[0] is True and calls == [3] and dialogs(app) == []
    app.handle_request(toasts.link("switch", 99, key=app.link_key))  # an account that is gone
    assert calls == [3]
    app.root.withdraw()
    app.handle_request("foxusageswap://dashboard")                  # a link from an older version: just the window
    assert app._window_visible()
    app.root.withdraw()
    app.handle_request("show")
    assert app._window_visible()
    app.root.withdraw()
    app.handle_request("foxusageswap://remove/3")                   # not a command: just show the window
    assert app._window_visible() and dialogs(app) == [] and not app.errors


def test_a_link_from_elsewhere_must_be_confirmed_before_it_switches(make_app, monkeypatch):
    app = make_app()
    calls = fake_switch(monkeypatch)
    for forged in ("foxusageswap://switch/3", "foxusageswap://switch/3?k=guess", "foxusageswap://best"):
        app.root.withdraw()
        app.handle_request(forged)                                  # what a web page could open
        assert calls == [] and app._window_visible()
        text = dialog_text(dialogs(app)[-1])
        assert "Switch to work?" in text and "A link asked the app to switch" in text
        close_dialogs(app)
    app.handle_request("foxusageswap://switch/3")
    confirm(app)                                                    # the person agrees: now it switches
    assert base.next_result(app)[0] is True and calls == [3]
    app.handle_request("foxusageswap://switch/2")                   # already in use
    assert "already using personal" in toast_text(app) and len(calls) == 1
    app.handle_request("foxusageswap://switch/99")
    assert "not here any more" in toast_text(app) and dialogs(app) == []


def test_a_malformed_link_cannot_stop_the_app(make_app, monkeypatch):
    app = make_app(single_instance=FakeInstance())
    for bad in ("foxusageswap://switch/\u00b2", "foxusageswap://switch/99999999999", "foxusageswap://%00", "garbage" + chr(0)):
        app.handle_request(bad)                                     # treated as "show the window"
        assert app._window_visible() and dialogs(app) == []

    def explode(_request):
        raise RuntimeError("boom")
    monkeypatch.setattr(app, "handle_request", explode)
    app.services.single_instance.requests.append("anything")
    pump(app, lambda: app.services.single_instance.requests == [])
    loads = []
    monkeypatch.setattr(app, "refresh", lambda: loads.append(1))
    app.tray_commands.put(("refresh",))                             # the loop is still running afterwards
    pump(app, lambda: loads == [1])


def test_a_link_that_arrives_before_the_accounts_waits_for_them(make_app, monkeypatch):
    app = make_app()
    calls = fake_switch(monkeypatch)
    snap, app.snapshot = app.snapshot, None                         # as right after a cold start
    app.handle_request(toasts.link("switch", 3, key=app.link_key))
    assert calls == [] and app.pending_request is not None
    app.root.withdraw()
    app.handle_request("foxusageswap://show")                       # harmless ones need no accounts
    assert app._window_visible()
    app.snapshot = snap
    app.refresh()
    pump(app, lambda: calls == [3])
    assert app.pending_request is None


def test_quit_request_closes_the_app(make_app):
    app = make_app()
    app._set_strip("taskbar")
    app.handle_request("quit")
    assert app.closing


class FakeInstance:
    def __init__(self, *requests):
        self.requests = list(requests)

    def consume(self):
        return self.requests.pop(0) if self.requests else None


def test_requests_are_picked_up_by_the_poll_loop(make_app):
    instance = FakeInstance("show")
    app = make_app(single_instance=instance)
    assert instance.requests == [] and not app._window_visible()    # a stale note from an earlier run is dropped
    instance.requests.append("foxusageswap://show")
    pump(app, lambda: app._window_visible())


# ---------- the app's own update ----------

def updating_app(make_app, found=NEW, download=None, swap=None):
    swapped = []
    target = Path("C:/update/FoXUsageSwap-9.9.9.exe")

    def fetch_file(release, progress):
        progress(release.size // 2, release.size)
        progress(release.size, release.size)
        return target
    app = make_app(app_release=lambda: found, app_download=download or fetch_file,
                   app_swap=swap or (lambda path, sha256: swapped.append((path, sha256))))
    settle(app)
    return app, swapped, target


def test_update_asks_then_downloads_swaps_and_quits(make_app):
    app, swapped, target = updating_app(make_app)
    app._check_app(force=True)
    pump(app, lambda: dialogs(app) != [])
    text = dialog_text(dialogs(app)[-1])
    assert "9.9.9 is available" in text and f"You have {APP_VERSION}" in text and "restarts by itself" in text
    assert "42 MB" in text and swapped == []                         # nothing happens before the answer
    assert any(n.action == "Update" and "9.9.9" in n.text for n in app._notices())
    confirm(app)
    pump(app, lambda: swapped == [(target, NEW.sha256)])           # the checksum travels with the file
    assert app.app_busy.startswith("Restarting")
    pump(app, lambda: app.closing)


def test_update_is_offered_once_when_the_window_opens(make_app):
    app, _swapped, _target = updating_app(make_app)
    app.show_window()
    app._check_app()
    pump(app, lambda: dialogs(app) != [])
    assert app.app_asked == "9.9.9"
    close_dialogs(app)
    assert app._offer_app_update() is False                         # said no: not asked again for this version
    app._ask_update_app()                                           # the Update button still works
    assert "9.9.9 is available" in dialog_text(dialogs(app)[-1])
    close_dialogs(app)


def test_update_found_in_the_tray_sends_a_notification_with_a_button(make_app, monkeypatch):
    app, _swapped, _target = updating_app(make_app)
    assert "app-update|9.9.9" in app.settings.notified               # the check at start already said it once
    app.settings = app.settings.with_changes(notified=())
    sent = capture_notifications(app, monkeypatch)
    app._check_app()
    pump(app, lambda: sent != [])
    app._check_app()
    settle(app)
    assert len(sent) == 1                                            # and only once per version
    message, buttons = sent[0]
    assert "9.9.9 is available" in message and [b.link for b in buttons] == [toasts.link("update")]
    assert dialogs(app) == []
    app.handle_request(toasts.link("update"))                        # the button: asks in the window
    assert "9.9.9 is available" in dialog_text(dialogs(app)[-1])
    close_dialogs(app)


def test_no_update_is_reported_only_when_asked(make_app):
    app, _swapped, _target = updating_app(make_app, found=SAME)
    app.show_window()
    app._check_app()
    settle(app)
    assert dialogs(app) == [] and "newest version" not in toast_text(app)
    app._check_app(force=True)
    pump(app, lambda: "is the newest version" in toast_text(app))
    assert not app.app_update_available() and not any("available" in n.text for n in app._notices())


def test_nothing_on_github_is_said_plainly(make_app):
    app, _swapped, _target = updating_app(make_app, found=None)
    app.show_window()
    app._check_app(force=True)
    pump(app, lambda: "No newer version" in toast_text(app))


def test_a_failed_check_does_not_break_the_app(make_app):
    def explode():
        raise RuntimeError("boom")
    app = make_app(app_release=explode)
    settle(app)
    shown = []
    real_show = app.toast.show
    app.toast.show = lambda message, *args, **kwargs: shown.append(message) or real_show(message, *args, **kwargs)
    app.show_window()
    app._check_app(force=True)
    try:
        pump(app, lambda: any("No newer version" in m for m in shown), seconds=15)
    except AssertionError:
        raise AssertionError(f"toasts shown: {shown}, checking: {app.app_checking}") from None
    assert not app.errors


def test_a_failed_download_is_reported_and_can_be_retried(make_app):
    def broken(_release, _progress):
        raise UpdateError("The downloaded file does not match the checksum on GitHub.")
    app, swapped, _target = updating_app(make_app, download=broken)
    app.show_window()
    app._check_app(force=True)
    pump(app, lambda: dialogs(app) != [])
    confirm(app)
    pump(app, lambda: "does not match the checksum" in toast_text(app))
    assert app.app_busy == "" and swapped == [] and not app.closing
    assert any(n.action == "Update" for n in app._notices())


def test_a_failed_swap_keeps_the_app_running(make_app):
    def refuse(_path, _sha256):
        raise UpdateError("Could not start the updater: blocked")
    app, _swapped, _target = updating_app(make_app, swap=refuse)
    app.show_window()
    app._check_app(force=True)
    pump(app, lambda: dialogs(app) != [])
    confirm(app)
    pump(app, lambda: "Could not start the updater" in toast_text(app))
    assert app.app_busy == "" and not app.closing


def test_a_copy_run_from_source_opens_the_release_page(make_app, monkeypatch):
    opened = []
    monkeypatch.setattr(app_updates, "open_page", opened.append)
    app = make_app(app_release=lambda: NEW)                          # no download or swap: not the packaged app
    settle(app)
    app._check_app(force=True)
    pump(app, lambda: dialogs(app) != [])
    assert "cannot replace itself" in dialog_text(dialogs(app)[-1])
    confirm(app)
    assert opened == [NEW.page] and not app.closing


def test_only_github_pages_are_opened(monkeypatch):
    opened = []
    monkeypatch.setattr(app_updates.webbrowser, "open", opened.append)
    for url in ("file:///C:/Windows/System32/calc.exe", "http://github.com/example", "https://evil.example/x", ""):
        app_updates.open_page(url)
    assert opened == []
    app_updates.open_page(NEW.page)
    assert opened == [NEW.page]


def test_update_waits_for_a_switch_in_progress(make_app):
    app, swapped, _target = updating_app(make_app)
    app.show_window()
    app.app_release = NEW
    app.switching = True
    app._ask_update_app()
    assert dialogs(app) == [] and "Wait for the current switch" in toast_text(app)
    app.switching = False
    app.app_busy = "Downloading the update… 40%"
    app._ask_update_app()
    assert dialogs(app) == [] and "already downloading" in toast_text(app) and swapped == []
    app.app_busy = ""


def test_settings_show_the_app_version_and_the_update(make_app):
    app, _swapped, _target = updating_app(make_app)
    app.show_window()
    app.app_release, app.app_asked = NEW, NEW.version
    app.open_settings(section=5)
    c = app.settings_dialog.canvas
    texts = " | ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")
    assert APP_VERSION in texts and "9.9.9" in texts
    app.settings_dialog.destroy()


def test_tray_check_for_updates_checks_only_the_app(make_app):
    checks = []
    app = make_app(app_release=lambda: checks.append("app") or SAME,
                   versions=lambda: checks.append("cswap") or "1.4.0")
    app.show_window()
    settle(app)
    pump(app, lambda: "cswap" in checks)
    checks.clear()
    app._handle_tray(("check_updates",))
    pump(app, lambda: "app" in checks)
    assert "cswap" not in checks                                   # FoX never checks for cswap updates


# ---------- plan badges ----------

@pytest.mark.parametrize("kind,label", [("free", "Free"), ("pro", "Pro"), ("max", "Max"), ("ultra", "Ultra"),
                                        ("team", "Team"), ("enterprise", "Enterprise"), ("lapsed", "Expired"),
                                        ("other", "Custom")])
def test_every_plan_badge_draws_an_icon_and_its_name(make_app, kind, label):
    app = make_app()
    canvas = tk.Canvas(app.root)
    plan = Plan(label=label, kind=kind)
    width = ui_plan.draw_plan_badge(canvas, app.ui, 0, 20, plan)
    texts = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
    images = [i for i in canvas.find_all() if canvas.type(i) == "image"]
    assert label.upper() in texts and width == ui_plan.badge_width(app.ui, plan) > 0
    if kind == "ultra":
        assert len(images) == 2 and len(texts) == 1                 # pill + the drawn gem
    else:
        assert ui_plan.plan_glyph(kind) in texts and len(images) == 1
    ui_plan.draw_plan_text(canvas, app.ui, 0, 60, plan, color=t.TEXT, font=app.ui.fonts.body, anchor="center")
    ui_plan.draw_plan_text(canvas, app.ui, 0, 90, None, color=t.TEXT, font=app.ui.fonts.body)
    assert "Unknown" in [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
    canvas.destroy()
