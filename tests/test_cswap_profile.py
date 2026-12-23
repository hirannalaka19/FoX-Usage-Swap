import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import cswap_profile as plans  # noqa: E402
from cswap_data import parse_snapshot  # noqa: E402


def write_config(path: Path, email: str, org_type: str, **extra) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    oauth = {"emailAddress": email, "organizationType": org_type, "accessToken": "never-read", **extra}
    path.write_text(json.dumps({"numStartups": 3, "oauthAccount": oauth}), encoding="utf-8")


def snap(*accounts):
    return parse_snapshot(json.dumps({"accounts": list(accounts)}))


def test_enrich_reads_backup_and_live_profiles(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    configs = tmp_path / ".claude-swap-backup" / "configs"
    write_config(configs / ".claude-config-2-a@x.com.json", "a@x.com", "claude_pro", organizationName="Backup Org")
    write_config(configs / ".claude-config-3-b@x.com.json", "b@x.com", "claude_pro", organizationName="Old Org")
    # the live profile wins for the active account (fresher than the backup)
    write_config(tmp_path / ".claude.json", "b@x.com", "claude_max", organizationName="Live Org")
    result = plans.enrich(snap(
        {"number": 2, "email": "a@x.com", "active": False},
        {"number": 3, "email": "b@x.com", "active": True},
        {"number": 4, "email": "c@x.com", "active": False},
    ), home=tmp_path)
    assert [a.profile.organization if a.profile else None for a in result.accounts] == ["Backup Org", "Live Org", None]


def test_live_profile_for_other_email_is_ignored(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    write_config(tmp_path / ".claude.json", "someone-else@x.com", "claude_max", organizationName="Not Mine")
    write_config(tmp_path / ".claude-swap-backup" / "configs" / ".claude-config-2-a@x.com.json", "a@x.com",
                 "claude_pro", organizationName="Mine")
    result = plans.enrich(snap({"number": 2, "email": "a@x.com", "active": True}), home=tmp_path)
    assert result.accounts[0].profile.organization == "Mine"


def test_plan_comes_from_cswap_not_from_the_saved_profile(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    write_config(tmp_path / ".claude.json", "a@x.com", "claude_max", userRateLimitTier="default_claude_max_20x")
    result = plans.enrich(snap({"number": 2, "email": "a@x.com", "active": True, "plan": {"label": "Ultra"}},
                               {"number": 3, "email": "b@x.com"}), home=tmp_path)
    assert [a.plan.label if a.plan else None for a in result.accounts] == ["Ultra", None]


def test_claude_config_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "custom"))
    assert plans.live_config_path(tmp_path) == tmp_path / "custom" / ".claude.json"


def test_read_oauth_account_handles_bad_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert plans.read_oauth_account(bad) is None
    assert plans.read_oauth_account(tmp_path / "missing.json") is None
    odd = tmp_path / "odd.json"
    odd.write_text(json.dumps({"oauthAccount": "nope"}), encoding="utf-8")
    assert plans.read_oauth_account(odd) is None


# ---------- profile details ----------

def test_profile_from_oauth_reads_details():
    prof = plans.profile_from_oauth({
        "organizationType": "claude_team", "seatTier": "team_standard", "organizationRole": "user",
        "organizationName": "Example Org", "subscriptionCreatedAt": "2026-10-17T12:37:43Z",
        "hasExtraUsageEnabled": False,
    })
    assert (prof.role, prof.organization, prof.extra_usage_enabled) == ("user", "Example Org", False)
    assert prof.subscribed_since.year == 2026


def test_profile_from_oauth_missing():
    assert plans.profile_from_oauth(None) is None
    empty = plans.profile_from_oauth({})
    assert (empty.role, empty.organization, empty.extra_usage_enabled) == (None, None, None)


# ---------- cswap settings ----------

def claude_settings(text: str) -> None:
    path = plans.claude_settings_path()              # a temp file in every test (conftest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("value,expected", [("1", True), ("true", True), (" ON ", True), ("0", False),
                                            ("", False), (1, False), (None, False)])
def test_open_chats_carry_on_only_with_claude_codes_switch_on(value, expected):
    claude_settings(json.dumps({"env": {plans.ACCOUNT_DIALOG_FLAG: value, "SOMETHING_ELSE": "1"}, "model": "x"}))
    assert plans.chats_carry_on() is expected


@pytest.mark.parametrize("text", ["{not json", json.dumps({"env": "odd"}), json.dumps(["a list"]), json.dumps({})])
def test_an_unreadable_claude_settings_file_means_chats_do_not_carry_on(text):
    claude_settings(text)
    assert plans.chats_carry_on() is False


def test_without_claude_codes_settings_file_chats_do_not_carry_on():
    assert not plans.claude_settings_path().exists() and plans.chats_carry_on() is False


def test_the_switch_for_open_chats_can_come_from_the_environment(monkeypatch):
    monkeypatch.setenv(plans.ACCOUNT_DIALOG_FLAG, "1")
    assert plans.chats_carry_on() is True


def test_claude_codes_settings_are_looked_for_where_claude_code_keeps_them(real_claude_settings_path, tmp_path,
                                                                           monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    assert real_claude_settings_path(tmp_path) == tmp_path / ".claude" / "settings.json"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "elsewhere"))
    assert real_claude_settings_path(tmp_path) == tmp_path / "elsewhere" / "settings.json"


def test_cswap_settings_from_files(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    root = tmp_path / ".claude-swap-backup"
    root.mkdir()
    (root / "sequence.json").write_text(json.dumps({"accounts": {
        "2": {"email": "a@x.com", "priority": 3, "threshold": 80, "disabled": True},
        "3": {"email": "b@x.com"},
    }}), encoding="utf-8")
    (root / "mappings.json").write_text(json.dumps({"mappings": {
        r"c:\work\repo": {"email": "a@x.com"}, r"c:\other": {"email": "A@X.com"}, "bad": "x",
    }}), encoding="utf-8")
    (root / "settings.json").write_text(json.dumps({"autoswitch": {"threshold": 85}}), encoding="utf-8")
    result = plans.enrich(snap({"number": 2, "email": "a@x.com"}, {"number": 3, "email": "b@x.com"}), home=tmp_path)
    a, b = (acct.settings for acct in result.accounts)
    assert (a.priority, a.threshold, a.threshold_overridden, a.disabled) == (3, 80.0, True, True)
    assert a.folders == (r"c:\other", r"c:\work\repo")
    assert (b.priority, b.threshold, b.threshold_overridden, b.disabled, b.folders) == (0, 85.0, False, False, ())


def test_cswap_settings_defaults_without_files(tmp_path):
    result = plans.enrich(snap({"number": 2, "email": "a@x.com"}), home=tmp_path)
    s = result.accounts[0].settings
    assert (s.priority, s.threshold, s.disabled, s.folders) == (0, plans.DEFAULT_THRESHOLD, False, ())
