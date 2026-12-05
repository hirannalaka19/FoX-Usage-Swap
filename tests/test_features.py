"""Tests for the feature logic: sync detection, alerts, history, sort/search, tools."""

import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import alerts  # noqa: E402
import app_settings as cfg  # noqa: E402
import cswap_tools as tools  # noqa: E402
import history as hist  # noqa: E402
import resources  # noqa: E402
import system_integration as sysint  # noqa: E402
import view  # noqa: E402
from cswap_actions import SwitchResult  # noqa: E402
from cswap_data import parse_snapshot  # noqa: E402

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
NOW_LOCAL = datetime(2026, 11, 24, 18, 6, 30)


def iso(delta: timedelta) -> str:
    return (NOW + delta).isoformat()


def acct(number, name, *, active=False, status="ok", five=10.0, seven=20.0, expiry_days=20.0,
         five_reset=timedelta(hours=2), seven_reset=timedelta(days=3), **extra):
    usage = {"fiveHour": {"pct": five, "resetsAt": iso(five_reset)},
             "sevenDay": {"pct": seven, "resetsAt": iso(seven_reset)}}
    raw = {"number": number, "email": f"{name}@example.com", "alias": name, "active": active,
           "usageStatus": status, "loginExpiresAt": iso(timedelta(days=expiry_days)),
           "usageFetchedAt": iso(timedelta(minutes=-1))}
    if status == "ok":
        raw["usage"] = usage
    else:
        raw.update(usage=None, lastGoodUsage=usage, lastGoodFetchedAt=iso(timedelta(hours=-15)))
    raw.update(extra)
    return raw


def snap(*accounts, **top):
    return parse_snapshot(json.dumps({"schemaVersion": 1, "accounts": list(accounts), **top}), now=NOW)


# ---------- data format ----------

def test_schema_change_adds_notice():
    s = parse_snapshot(json.dumps({"schemaVersion": 2, "accounts": []}))
    assert "version 2" in s.notices[0]
    assert snap(acct(2, "a")).notices == ()


# ---------- alerts ----------

def test_usage_alert_at_threshold_once_per_cycle():
    s = snap(acct(2, "busy", seven=93), acct(3, "calm", seven=40))
    found = alerts.usage_alerts(s.accounts, NOW, 90)
    assert [a.message for a in found] == ["busy: 7-day usage is at 93%."]
    fresh, remembered = alerts.pending(found, ())
    assert len(fresh) == 1
    assert alerts.pending(found, remembered) == ([], remembered)


def test_active_account_out_of_usage_names_best_next():
    s = snap(acct(2, "main", active=True, five=100), acct(3, "spare", five=5, seven=5))
    messages = [a.message for a in alerts.usage_alerts(s.accounts, NOW, 90)]
    assert messages == ["main is out of 5-hour usage. Best next: spare."]


def test_stale_accounts_do_not_raise_usage_alerts():
    s = snap(acct(2, "old", status="relogin_required", seven=99))
    assert alerts.usage_alerts(s.accounts, NOW, 90) == []


def test_reset_alert_when_a_full_window_passes_its_reset_time():
    before = snap(acct(2, "busy", five=100, five_reset=timedelta(minutes=-1)))
    found = alerts.reset_alerts(before.accounts, before.accounts, NOW, 90)
    assert [a.message for a in found] == ["busy's 5-hour limit has reset."]
    assert alerts.reset_alerts((), snap(acct(2, "busy", five=30, five_reset=timedelta(minutes=-1))).accounts, NOW, 90) == []


def test_login_alerts_for_expiring_and_expired():
    s = snap(acct(2, "soon", expiry_days=2.5), acct(3, "dead", status="relogin_required"), acct(4, "fine", expiry_days=20))
    messages = [a.message for a in alerts.login_alerts(s.accounts, NOW)]
    assert messages[0].startswith("soon's login expires in 2 days") and messages[1].startswith("dead needs a re-login")
    assert len(messages) == 2


# ---------- history ----------

def test_history_records_with_gap_and_reloads(tmp_path):
    path = tmp_path / "history.jsonl"
    h = hist.History(path, now=NOW)
    first = snap(acct(2, "a", seven=20))
    assert h.add(first) == 1
    assert h.add(first) == 0                                  # same reading, inside the gap
    later = snap(acct(2, "a", seven=35, usageFetchedAt=iso(timedelta(minutes=30))))
    assert h.add(later) == 1
    reloaded = hist.History(path, now=NOW + timedelta(hours=1))
    series = reloaded.series("A@example.com", "7d", NOW + timedelta(hours=1))
    assert [pct for _x, pct in series] == [20.0, 35.0]
    assert all(0 <= x <= 1 for x, _pct in series)


def test_history_drops_old_and_bad_lines(tmp_path):
    path = tmp_path / "history.jsonl"
    old = int((NOW - timedelta(days=hist.KEEP_DAYS + 5)).timestamp())
    recent = int((NOW - timedelta(days=1)).timestamp())
    path.write_text(f'{{"t":{old},"e":"a@x.com","w":{{"7d":50}}}}\nnot json\n{{"t":{recent},"e":"a@x.com","w":{{"7d":60}}}}\n',
                    encoding="utf-8")
    h = hist.History(path, now=NOW)
    assert [pct for _x, pct in h.series("a@x.com", "7d", NOW)] == [60.0]
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1      # compacted


def test_history_skips_stale_accounts(tmp_path):
    h = hist.History(tmp_path / "h.jsonl", now=NOW)
    assert h.add(snap(acct(2, "old", status="relogin_required"))) == 0


# ---------- search / sort / drag ----------

def test_search_matches_all_words_across_fields():
    accounts = snap(acct(2, "personal"), acct(3, "work")).accounts
    assert [a.name for a in view.filter_accounts(accounts, "WORK example")] == ["work"]
    assert len(view.filter_accounts(accounts, "  ")) == 2
    assert view.filter_accounts(accounts, "nomatch") == []


def test_sort_modes():
    accounts = list(snap(acct(2, "zeta", five=80), acct(3, "alpha", active=True, five=10), acct(4, "mid", status="relogin_required")).accounts)
    assert [a.name for a in view.sort_accounts(accounts, "name", (), NOW)] == ["alpha", "mid", "zeta"]
    assert [a.name for a in view.sort_accounts(accounts, "room", (), NOW)] == ["alpha", "zeta", "mid"]
    assert [a.name for a in view.sort_accounts(accounts, "custom", (), NOW)] == ["alpha", "zeta", "mid"]
    assert [a.name for a in view.sort_accounts(accounts, "custom", ("mid@example.com",), NOW)][0] == "mid"


def test_move_before_and_drop_index():
    assert view.move_before(["a", "b", "c"], "c", "a") == ("c", "a", "b")
    assert view.move_before(["a", "b", "c"], "a", None) == ("b", "c", "a")
    assert view.move_before(["a", "b", "c"], "b", "b") == ("a", "b", "c")
    assert view.move_before(["a", "b"], "zzz", "a") == ("a", "b")
    assert view.drop_index([50, 150, 250], 160) == 2 and view.drop_index([50, 150], 10) == 0


# ---------- cswap tools ----------

@pytest.mark.parametrize("text,value", [("0", 0), (" 1000 ", 1000), ("7", 7)])
def test_parse_priority(text, value):
    assert tools.parse_priority(text) == value


@pytest.mark.parametrize("text", ["", "abc", "-1", "1001", "2.5"])
def test_parse_priority_rejects(text):
    with pytest.raises(ValueError):
        tools.parse_priority(text)


@pytest.mark.parametrize("text,value", [("85", 85.0), ("99.9%", 99.9), (" 40 ", 40.0)])
def test_parse_threshold(text, value):
    assert tools.parse_threshold(text) == value


@pytest.mark.parametrize("text", ["", "x", "39", "100", "99.95"])
def test_parse_threshold_rejects(text):
    with pytest.raises(ValueError):
        tools.parse_threshold(text)


class FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def test_setting_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "_run_cswap", lambda args: calls.append(args) or FakeProc())
    assert tools.set_priority(3, 5).ok and tools.set_priority(3, None).ok
    assert tools.set_threshold(3, 85.0).message == "Switch-away point set to 85%"
    assert tools.set_threshold(3, None).ok
    assert tools.set_paused(3, True).ok and tools.set_paused(3, False).ok
    assert calls == [["priority", "3", "5"], ["priority", "3", "--unset"], ["threshold", "3", "85"],
                     ["threshold", "3", "--unset"], ["disable", "3"], ["enable", "3"]]


def test_setting_command_failure_surfaces_cswap_message(monkeypatch):
    monkeypatch.setattr(tools, "_run_cswap", lambda args: FakeProc(2, stderr="Error: bad value\n"))
    assert tools.set_threshold(3, 60.0) == SwitchResult(False, "Error: bad value")


def test_terminal_command_and_env():
    account = snap(acct(7, "my acct")).accounts[0]
    cmd = tools.terminal_command(account, r"C:\bin\cswap.exe")
    assert cmd[:2] == ["cmd.exe", "/k"] and cmd[-3:] == [r"C:\bin\cswap.exe", "run", "7"]
    assert " " not in cmd[3]
    env = tools.terminal_env(r"C:\tools\claude\claude.exe", {"PATH": r"C:\Windows"})
    assert env["PATH"].split(";")[0] == r"C:\tools\claude"
    assert tools.terminal_env(None, {"PATH": "x"}) == {"PATH": "x"}


def test_auto_switcher_start_stop_and_pid_file(monkeypatch, tmp_path):
    events = []

    class Proc:
        pid = 4242

        def poll(self):
            return None

    monkeypatch.setattr(tools, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(tools.subprocess, "Popen", lambda cmd, **kw: events.append(cmd) or Proc())
    monkeypatch.setattr(tools, "kill_tree", lambda pid: events.append(("kill", pid)))
    pid_file = tmp_path / "auto.pid"
    auto = tools.AutoSwitcher(pid_file)
    auto.start()
    auto.start()                                   # second start is a no-op
    assert auto.running and events == [["cswap.exe", "auto"]] and pid_file.read_text() == "4242"
    auto.stop()
    assert not auto.running and events[-1] == ("kill", 4242) and not pid_file.exists()


def test_auto_switcher_stops_a_leftover_process_only_if_it_is_cswap(monkeypatch, tmp_path):
    killed = []
    monkeypatch.setattr(tools, "kill_tree", killed.append)
    pid_file = tmp_path / "auto.pid"
    pid_file.write_text("777", encoding="utf-8")
    monkeypatch.setattr(tools, "process_name", lambda pid: "cswap.EXE")
    assert tools.AutoSwitcher(pid_file).stop_stale() is True and killed == [777] and not pid_file.exists()
    pid_file.write_text("888", encoding="utf-8")
    monkeypatch.setattr(tools, "process_name", lambda pid: "notepad.exe")       # id reused by another program
    assert tools.AutoSwitcher(pid_file).stop_stale() is False and killed == [777]
    assert tools.AutoSwitcher(tmp_path / "none.pid").stop_stale() is False
    assert tools.AutoSwitcher().stop_stale() is False


def test_tasklist_row_parsing_and_lookup(monkeypatch):
    row = chr(34) + "cswap.EXE" + chr(34) + "," + chr(34) + "512" + chr(34)
    assert tools.parse_tasklist_name(row + chr(10)) == "cswap.EXE"
    assert tools.parse_tasklist_name("INFO: No tasks are running which match the specified criteria.") == ""
    assert tools.parse_tasklist_name("") == ""
    monkeypatch.setattr(tools.subprocess, "run", lambda *a, **k: FakeProc(stdout=row))
    assert tools.process_name(512) == "cswap.EXE"

    def slow(*_a, **_k):
        raise tools.subprocess.TimeoutExpired("tasklist", 1)

    monkeypatch.setattr(tools.subprocess, "run", slow)
    assert tools.process_name(512) == ""          # unknown: a leftover is then left alone


# ---------- settings / system ----------

def test_new_settings_round_trip_and_validation(tmp_path):
    path = tmp_path / "s.json"
    s = cfg.AppSettings(theme="light", zoom=1.15, compact=True, sort="room", alert_threshold=80,
                        hotkey_enabled=True, auto_switch=True).with_note("Me@X.com", "  renews   Dec 5 ")
    assert cfg.save(s, path) and cfg.load(path) == s
    assert s.note_for("me@x.com") == "renews Dec 5"
    assert s.with_note("me@x.com", "").notes == ()
    bad = cfg.from_dict({"theme": "neon", "zoom": 7, "sort": "x", "alert_threshold": 12, "notes": {"a@x.com": 5}})
    assert (bad.theme, bad.zoom, bad.sort, bad.alert_threshold, bad.notes) == ("system", 1.0, "custom", 90, ())


def test_launch_and_autostart_commands(monkeypatch, tmp_path):
    monkeypatch.setattr(resources.sys, "frozen", False, raising=False)
    cmd = resources.launch_command(tmp_path / "FoXUsageSwap.pyw")
    assert cmd[-1].endswith("FoXUsageSwap.pyw") and len(cmd) == 2
    monkeypatch.setattr(resources.sys, "frozen", True, raising=False)
    assert resources.launch_command() == [resources.sys.executable]
    assert sysint.autostart_command().endswith(sysint.START_HIDDEN_FLAG)


def test_single_instance_second_copy_is_refused_and_can_request_show(tmp_path):
    name = f"Local\\FoXUsageSwapTest.{uuid.uuid4().hex}"
    first, second = sysint.SingleInstance(name, tmp_path), sysint.SingleInstance(name, tmp_path)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
        second.send()
        assert first.consume() == "show"
        assert first.consume() is None
        second.send("foxusageswap://switch/6")
        assert first.consume() == "foxusageswap://switch/6"
    finally:
        second.release()
        first.release()
