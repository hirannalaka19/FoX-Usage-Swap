import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cswap_data import (  # noqa: E402
    CswapError,
    format_age,
    format_clock,
    format_countdown,
    parse_snapshot,
    parse_time,
)

NOW = datetime(2026, 11, 3, 16, 40, tzinfo=timezone.utc)

SAMPLE = {
    "schemaVersion": 1,
    "activeAccountNumber": 2,
    "accounts": [
        {
            "number": 2,
            "email": "me@example.com",
            "organizationName": "Personal",
            "active": True,
            "usageStatus": "relogin_required",
            "usage": None,
            "alias": "personal",
            "lastGoodUsage": {
                "fiveHour": {"pct": 21.0, "resetsAt": "2026-10-30T18:10:00+00:00"},
                "sevenDay": {"pct": 72.0, "resetsAt": "2026-11-01T13:00:01+00:00"},
            },
            "lastGoodFetchedAt": "2026-10-30T15:11:20Z",
        },
        {
            "number": 3,
            "email": "work@example.com",
            "organizationName": "Work",
            "active": False,
            "usageStatus": "ok",
            "alias": "work",
            "usageFetchedAt": "2026-11-03T16:37:23Z",
            "usage": {
                "fiveHour": {"pct": 100.0, "resetsAt": "2026-11-03T16:50:00+00:00"},
                "sevenDay": {
                    "pct": 86.0,
                    "resetsAt": "2026-11-07T12:00:00+00:00",
                    "expectedPct": 45.6,
                    "aheadOfPace": True,
                    "willLastToReset": False,
                },
                "scoped": [{"name": "Fable", "pct": 40.0, "resetsAt": "2026-11-07T12:00:00Z"}],
                "spend": {"used": 12.5, "limit": 50, "pct": 25, "currency": "USD"},
            },
        },
        "not-an-account",
    ],
}


def load():
    return parse_snapshot(json.dumps(SAMPLE), now=NOW)


def test_parses_only_valid_accounts():
    snap = load()
    assert [a.number for a in snap.accounts] == [2, 3]


def test_falls_back_to_last_good_usage_and_marks_stale():
    acct = load().accounts[0]
    assert acct.stale is True
    assert acct.status_text == "Re-login needed"
    assert [w.label for w in acct.windows] == ["5h", "7d"]
    assert acct.fetched_at == datetime(2026, 10, 30, 15, 11, 20, tzinfo=timezone.utc)


def test_live_usage_includes_fable_and_spend():
    acct = load().accounts[1]
    assert acct.stale is False
    assert acct.status_text == ""
    assert acct.has_fable is True
    fable = acct.windows[-1]
    assert (fable.kind, fable.label, fable.pct) == ("scoped", "Fable", 40.0)
    week = acct.windows[1]
    assert (week.expected_pct, week.ahead_of_pace, week.will_last) == (45.6, True, False)
    assert acct.spend is not None and acct.spend.used == 12.5 and acct.spend.limit == 50.0


def test_account_without_fable_reports_none():
    assert load().accounts[0].has_fable is False


def test_a_missing_account_tool_says_what_to_install():
    # The real finder is closed for every test (conftest), so this is the text it raises.
    import cswap_data
    import cswap_version
    assert "is not installed" in cswap_data.MISSING_TOOL
    assert cswap_data.MISSING_TOOL.endswith("Install it with: uv tool install claude-swap")
    assert cswap_version.UPGRADE_HINT == "uv tool upgrade claude-swap"


def test_reading_problems_are_said_in_plain_words():
    import cswap_data
    with pytest.raises(cswap_data.CswapError, match="in a form the app cannot read"):
        cswap_data.parse_snapshot("not json")
    with pytest.raises(cswap_data.CswapError, match="account list is missing"):
        cswap_data.parse_snapshot("{}")
    newer = cswap_data.parse_snapshot(json.dumps({"schemaVersion": 99, "accounts": []}))
    assert newer.notices == ("The account data has a newer format (version 99). Some details may be missing.",)


def test_switch_command_prefers_alias():
    assert load().accounts[1].switch_command == "cswap switch work"


@pytest.mark.parametrize("alias", [None, "", "has space", "x;rm"])
def test_switch_command_falls_back_to_number_for_unsafe_alias(alias):
    data = json.loads(json.dumps(SAMPLE))
    data["accounts"][1]["alias"] = alias
    acct = parse_snapshot(json.dumps(data)).accounts[1]
    assert acct.switch_command == "cswap switch 3"


def test_name_falls_back_to_email_user():
    data = json.loads(json.dumps(SAMPLE))
    data["accounts"][1]["alias"] = None
    assert parse_snapshot(json.dumps(data)).accounts[1].name == "work"


@pytest.mark.parametrize("raw", ["not json", "[]", '{"accounts": 5}'])
def test_rejects_bad_output(raw):
    with pytest.raises(CswapError):
        parse_snapshot(raw)


def test_ignores_malformed_windows():
    data = {"accounts": [{"email": "a@b.c", "usage": {"fiveHour": {"pct": "x"}, "scoped": [{"pct": 3}]}}]}
    acct = parse_snapshot(json.dumps(data)).accounts[0]
    assert acct.windows == ()
    assert acct.number == 0


@pytest.mark.parametrize(
    "delta,expected",
    [
        (timedelta(days=3, hours=19, minutes=5), "3d 19h"),
        (timedelta(hours=2, minutes=4), "2h 04m"),
        (timedelta(minutes=9, seconds=30), "9m"),
        (timedelta(seconds=20), "1m"),
        (timedelta(seconds=-5), "reset"),
    ],
)
def test_format_countdown(delta, expected):
    assert format_countdown(NOW + delta, NOW) == expected


def test_format_countdown_none():
    assert format_countdown(None, NOW) == ""


def test_format_clock_other_day_includes_date():
    assert format_clock(NOW + timedelta(days=4), NOW).startswith("Nov ")


def test_format_age():
    assert format_age(NOW - timedelta(seconds=10), NOW) == "just now"
    assert format_age(NOW - timedelta(minutes=5), NOW) == "5m ago"
    assert format_age(NOW - timedelta(hours=3), NOW) == "3h ago"
    assert format_age(NOW - timedelta(days=4), NOW) == "4d ago"
    assert format_age(None, NOW) == "unknown"


def test_parse_time_handles_z_and_garbage():
    assert parse_time("2026-11-03T16:37:23Z").tzinfo is not None
    assert parse_time("nope") is None
    assert parse_time(None) is None


# ---------- login expiry / run-out / formats ----------

from cswap_data import format_date, format_moment, format_until  # noqa: E402


def test_parses_login_expiry_and_run_out_time():
    data = json.loads(json.dumps(SAMPLE))
    data["accounts"][1]["loginExpiresAt"] = "2026-12-03T16:23:53Z"
    data["accounts"][1]["usage"]["sevenDay"]["projectedExhaustionAt"] = "2026-11-04T05:05:47Z"
    acct = parse_snapshot(json.dumps(data)).accounts[1]
    assert acct.login_expires_at == datetime(2026, 12, 3, 16, 23, 53, tzinfo=timezone.utc)
    assert acct.windows[1].runs_out_at == datetime(2026, 11, 4, 5, 5, 47, tzinfo=timezone.utc)


@pytest.mark.parametrize("delta,text,severity", [
    (timedelta(days=29, hours=3), "Login expires in 29 days", "ok"),
    (timedelta(days=3), "Login expires in 3 days", "warn"),
    (timedelta(hours=5), "Login expires in 5h", "warn"),
    (timedelta(minutes=20), "Login expires within the hour", "warn"),
    (timedelta(seconds=-1), "Login expired", "bad"),
])
def test_format_until(delta, text, severity):
    assert format_until(NOW + delta, NOW) == (text, severity)


def test_format_until_unknown():
    assert format_until(None, NOW) == ("Login expiry unknown", "unknown")


def test_format_moment_ranges():
    assert format_moment(None, NOW) == ""
    assert ":" in format_moment(NOW + timedelta(minutes=5), NOW)
    assert len(format_moment(NOW + timedelta(days=2), NOW).split()) == 2  # "Thu 05:05"
    assert format_moment(NOW + timedelta(days=20), NOW).startswith("Nov ")


def test_format_date():
    assert format_date(None) == "—"
    assert format_date(datetime(2026, 12, 2, 12, tzinfo=timezone.utc)).endswith("2026")


# ---------- plain-language usage problems ----------

from cswap_data import describe_problem  # noqa: E402


def problem_account(**fields):
    raw = {"number": 3, "email": "t@x.com", "active": False, "usageStatus": "ok",
           "usageFetchedAt": (NOW - timedelta(minutes=2)).isoformat(),
           "usage": {"fiveHour": {"pct": 10, "resetsAt": (NOW + timedelta(hours=1)).isoformat()}}}
    raw.update(fields)
    return parse_snapshot(json.dumps({"accounts": [raw]}), now=NOW).accounts[0]


STALE = {"usage": None, "lastGoodUsage": {"fiveHour": {"pct": 98}},
         "lastGoodFetchedAt": (NOW - timedelta(hours=1)).isoformat()}


def test_403_explains_and_offers_relogin():
    acct = problem_account(usageStatus="unavailable", usageError="http-403",
                           usageRetryAt=(NOW + timedelta(minutes=30)).isoformat(), **STALE)
    p = describe_problem(acct, NOW)
    assert p.title == "Claude refused the usage check" and p.offer_relogin and p.severity == "warn"
    assert "error 403" in p.detail and "numbers from 1h ago" in p.detail and "next check" in p.detail


def test_429_is_a_pause_without_relogin():
    p = describe_problem(problem_account(usageStatus="unavailable", usageError="http-429", **STALE), NOW)
    assert p.title == "Usage checks paused" and not p.offer_relogin


def test_past_retry_time_is_not_shown():
    acct = problem_account(usageStatus="unavailable", usageError="http-403",
                           usageRetryAt=(NOW - timedelta(minutes=5)).isoformat(), **STALE)
    assert "next check" not in describe_problem(acct, NOW).detail


def test_relogin_required_is_red():
    p = describe_problem(problem_account(usageStatus="relogin_required", **STALE), NOW)
    assert (p.title, p.severity, p.offer_relogin) == ("Session expired", "bad", True)


def test_other_errors_and_healthy_account():
    assert describe_problem(problem_account(usageError="timeout", usageStatus="unavailable"), NOW).title == "Usage unavailable"
    assert describe_problem(problem_account(usageError="http-401", usageStatus="unavailable"), NOW).title == "Login rejected"
    assert describe_problem(problem_account(), NOW) is None
