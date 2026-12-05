import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import cswap_actions as actions  # noqa: E402
from cswap_data import CswapError, headroom, parse_snapshot, recommend  # noqa: E402

NOW = datetime(2026, 11, 3, 17, 0, tzinfo=timezone.utc)


def iso(delta: timedelta) -> str:
    return (NOW + delta).isoformat()


def account(number, *, active=False, status="ok", five=10.0, seven=20.0, five_reset=None, alias=None):
    usage = {
        "fiveHour": {"pct": five, "resetsAt": five_reset or iso(timedelta(hours=2))},
        "sevenDay": {"pct": seven, "resetsAt": iso(timedelta(days=3))},
    }
    raw = {"number": number, "email": f"user{number}@example.com", "active": active,
           "usageStatus": status, "alias": alias}
    if status == "ok":
        raw["usage"] = usage
    else:
        raw["usage"] = None
        raw["lastGoodUsage"] = usage
    return raw


def snapshot(*accounts):
    return parse_snapshot(json.dumps({"accounts": list(accounts)}), now=NOW)


# ---------- alias rules ----------

@pytest.mark.parametrize("raw,expected", [("Work", "work"), (" team-2 ", "team-2"), ("a.b_c", "a.b_c")])
def test_normalize_alias_accepts(raw, expected):
    assert actions.normalize_alias(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "123", "-dash", "has space", "semi;colon", "x" * 33])
def test_normalize_alias_rejects(raw):
    with pytest.raises(ValueError):
        actions.normalize_alias(raw)


# ---------- sign-in command (cswap login) ----------

def test_relogin_command_runs_cswap_login_for_the_slot():
    cmd = actions.build_login_command(r"C:\bin\cswap.exe", r"C:\code\claude.exe", number=3, label="work")
    assert cmd[:4] == ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass"]
    assert cmd[cmd.index("-File") + 1].endswith("account_login.ps1")
    assert cmd[cmd.index("-Cswap") + 1] == r"C:\bin\cswap.exe"
    assert cmd[cmd.index("-ClaudeDir") + 1] == r"C:\code"            # Claude Code's folder goes on PATH
    assert cmd[cmd.index("-Number") + 1] == "3" and cmd[cmd.index("-Label") + 1] == "work"
    assert "-Browser" not in cmd and "-Email" not in cmd and "-RestoreNumber" not in cmd


def test_add_command_normalizes_alias_and_has_no_slot():
    cmd = actions.build_login_command("s", None, alias="Team-2", browser=True)
    assert "-Number" not in cmd and "-ClaudeDir" not in cmd and "-Browser" in cmd
    assert cmd[cmd.index("-Alias") + 1] == "team-2"


def test_label_is_cleaned_for_the_window_title():
    cmd = actions.build_login_command("s", None, number=2, label="a&b|c\"x")
    assert cmd[cmd.index("-Label") + 1] == "abcx"


@pytest.mark.parametrize("kwargs", [{"alias": "bad alias"}, {"number": 0}, {"number": -4}])
def test_login_command_rejects_bad_input(kwargs):
    with pytest.raises(CswapError):
        actions.build_login_command("c", "s", **kwargs)


def test_start_relogin_and_add_never_switch(monkeypatch):
    captured = []
    monkeypatch.setattr(actions, "find_claude", lambda: "claude.exe")
    monkeypatch.setattr(actions, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(actions, "_open_console", lambda cmd: captured.append(cmd) or "proc")
    acct = snapshot(account(2), account(3, active=True)).accounts[0]
    assert actions.start_relogin(acct) == "proc" and actions.start_add_account("x") == "proc"
    relogin, add = captured
    assert relogin[relogin.index("-Number") + 1] == "2" and "-Number" not in add
    assert not any("Restore" in part for part in relogin + add)


def test_start_add_account_requires_claude(monkeypatch):
    monkeypatch.setattr(actions, "find_claude", lambda: None)
    with pytest.raises(CswapError):
        actions.start_add_account(None)


# ---------- switch output ----------

def test_parse_switch_json_success():
    out = json.dumps({"switched": True, "message": "Switched to Account 3"})
    result = actions.parse_switch_output(out, 0)
    assert result.ok and result.message == "Switched to Account 3"


def test_parse_switch_json_failure():
    result = actions.parse_switch_output(json.dumps({"switched": False, "message": "nope"}), 1)
    assert not result.ok and result.message == "nope"


def test_parse_switch_plain_text():
    result = actions.parse_switch_output("line one\nSwitched!\n", 0)
    assert result.ok and result.message == "Switched!"


# ---------- finding Claude Code ----------

def test_find_claude_picks_newest_vscode_build(monkeypatch, tmp_path):
    monkeypatch.setattr(actions.shutil, "which", lambda _name: None)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    for version in ("2.1.9", "2.1.314", "2.1.40"):
        exe = tmp_path / ".vscode" / "extensions" / f"anthropic.claude-code-{version}-win32-x64" / "resources" / "native-binary" / "claude.exe"
        exe.parent.mkdir(parents=True)
        exe.write_text("")
    assert "2.1.314" in actions.find_claude(home=tmp_path)


def test_find_claude_none_when_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(actions.shutil, "which", lambda _name: None)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    assert actions.find_claude(home=tmp_path) is None


# ---------- headroom / best next ----------

def test_recommend_picks_inactive_account_with_most_room():
    snap = snapshot(account(1, active=True, five=5), account(2, five=60, seven=40), account(3, five=10, seven=30))
    assert recommend(snap.accounts, NOW) == 3


def test_recommend_ignores_stale_and_full_accounts():
    snap = snapshot(account(1, active=True), account(2, status="relogin_required"), account(3, seven=99))
    assert recommend(snap.accounts, NOW) is None


def test_reset_window_counts_as_empty():
    acct = snapshot(account(2, five=100, seven=30, five_reset=iso(timedelta(minutes=-1)))).accounts[0]
    assert headroom(acct, NOW) == 70.0


def test_needs_relogin_flag():
    accts = snapshot(account(1, status="relogin_required"), account(2)).accounts
    assert [a.needs_relogin for a in accts] == [True, False]


# ---------- cswap subprocess wrappers (subprocess faked) ----------

class FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def fake_run(monkeypatch, proc=None, exc=None):
    calls = []

    def run(args):
        calls.append(args)
        if exc:
            raise exc
        return proc

    monkeypatch.setattr(actions, "_run_cswap", run)
    return calls


def test_set_alias_runs_cswap_alias(monkeypatch):
    calls = fake_run(monkeypatch, FakeProc(0))
    result = actions.set_alias(2, "Work")
    assert calls == [["alias", "2", "work"]]
    assert result.ok and result.message == "Renamed to work"


def test_set_alias_empty_unsets(monkeypatch):
    calls = fake_run(monkeypatch, FakeProc(0))
    assert actions.set_alias(2, None).message == "Alias removed"
    assert calls == [["alias", "2", "--unset"]]


def test_set_alias_reports_cswap_error(monkeypatch):
    fake_run(monkeypatch, FakeProc(1, stderr="Error: alias 'work' already used\n"))
    result = actions.set_alias(2, "work")
    assert not result.ok and "already used" in result.message


def test_set_alias_timeout(monkeypatch):
    fake_run(monkeypatch, exc=actions.subprocess.TimeoutExpired("cswap", 1))
    assert not actions.set_alias(2, "work").ok


def test_switch_account_success(monkeypatch):
    calls = fake_run(monkeypatch, FakeProc(0, stdout=json.dumps({"switched": True, "message": "ok"})))
    assert actions.switch_account(3).ok
    assert calls == [["switch", "3", "--json"]]


def test_switch_account_prefers_stderr_on_failure(monkeypatch):
    fake_run(monkeypatch, FakeProc(2, stdout="", stderr="trace\nError: no such account\n"))
    result = actions.switch_account(9)
    assert not result.ok and result.message == "Error: no such account"


def test_switch_account_handles_missing_cswap(monkeypatch):
    fake_run(monkeypatch, exc=CswapError("cswap was not found"))
    assert actions.switch_account(3).message == "cswap was not found"


def test_run_cswap_passes_hidden_window_and_no_stdin(monkeypatch):
    seen = {}
    monkeypatch.setattr(actions, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(actions.subprocess, "run", lambda args, **kw: seen.update(args=args, **kw) or FakeProc())
    actions._run_cswap(["list"])
    assert seen["args"] == ["cswap.exe", "list"]
    assert seen["stdin"] is actions.subprocess.DEVNULL


# ---------- console launch ----------

def test_start_relogin_opens_a_new_console(monkeypatch):
    captured = {}
    monkeypatch.setattr(actions, "find_claude", lambda: "claude.exe")
    monkeypatch.setattr(actions, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(actions.subprocess, "Popen", lambda cmd, **kw: captured.update(cmd=cmd, **kw) or "proc")
    acct = snapshot(account(2), account(3, active=True)).accounts[0]
    assert actions.start_relogin(acct) == "proc"
    assert captured["creationflags"] == actions.CREATE_NEW_CONSOLE


def test_open_console_wraps_os_errors(monkeypatch):
    def boom(*_a, **_k):
        raise OSError("denied")

    monkeypatch.setattr(actions.subprocess, "Popen", boom)
    with pytest.raises(CswapError):
        actions._open_console(["x"])


def test_open_console_requires_script(monkeypatch, tmp_path):
    monkeypatch.setattr(actions, "LOGIN_SCRIPT", tmp_path / "missing.ps1")
    with pytest.raises(CswapError):
        actions._open_console(["x"])


def test_find_claude_prefers_path(monkeypatch):
    monkeypatch.setattr(actions.shutil, "which", lambda _name: r"C:\bin\claude.exe")
    assert actions.find_claude() == r"C:\bin\claude.exe"


def test_find_claude_uses_npm_shim(monkeypatch, tmp_path):
    monkeypatch.setattr(actions.shutil, "which", lambda _name: None)
    shim = tmp_path / "roaming" / "npm" / "claude.cmd"
    shim.parent.mkdir(parents=True)
    shim.write_text("")
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    assert actions.find_claude(home=tmp_path) == str(shim)


# ---------- remove ----------

def fake_run_with_answer(monkeypatch, proc):
    calls = []
    monkeypatch.setattr(actions, "_run_cswap", lambda args, answer=None: calls.append((args, answer)) or proc)
    return calls


def test_remove_account_confirms_on_stdin(monkeypatch):
    calls = fake_run_with_answer(monkeypatch, FakeProc(0, stdout="Removed Account-3 (b@x.com)\n"))
    result = actions.remove_account(3)
    assert calls == [(["remove", "3"], "y\n")]
    assert result.ok and result.message == "Removed account #3"


def test_remove_account_reports_cswap_refusal(monkeypatch):
    fake_run_with_answer(monkeypatch, FakeProc(1, stderr="Error: Account-3 has a live session; close it first\n"))
    result = actions.remove_account(3)
    assert not result.ok and "live session" in result.message


def test_remove_account_cancelled(monkeypatch):
    fake_run_with_answer(monkeypatch, FakeProc(0, stdout="Cancelled\n"))
    assert actions.remove_account(3).message == "cswap cancelled the removal."


def test_run_cswap_feeds_answer_instead_of_closed_stdin(monkeypatch):
    seen = {}
    monkeypatch.setattr(actions, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(actions.subprocess, "run", lambda args, **kw: seen.update(kw) or FakeProc())
    actions._run_cswap(["remove", "3"], answer="y\n")
    assert seen["input"] == "y\n" and "stdin" not in seen
