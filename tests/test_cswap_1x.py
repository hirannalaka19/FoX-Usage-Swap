"""Tests for cswap 1.x support: plan field, JSON settings, Ultra accounts, version and update."""

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import auto_rule  # noqa: E402
import cswap_profile  # noqa: E402
import cswap_version as cv  # noqa: E402
import error_log  # noqa: E402
from cswap_data import parse_plan, parse_snapshot  # noqa: E402

NOW = datetime.now(timezone.utc)


def row(number, name, *, active=False, plan=None, five=10.0, seven=20.0, no_five=False, **extra):
    usage = {"sevenDay": {"pct": seven, "resetsAt": (NOW + timedelta(days=3)).isoformat()}}
    if not no_five:
        usage["fiveHour"] = {"pct": five, "resetsAt": (NOW + timedelta(hours=2)).isoformat()}
    raw = {"number": number, "email": f"{name}@example.com", "alias": name, "active": active, "usageStatus": "ok",
           "usage": usage, "usageFetchedAt": (NOW - timedelta(minutes=1)).isoformat(),
           "loginExpiresAt": (NOW + timedelta(days=20 + number / 100)).isoformat(), **extra}
    if plan is not None:
        raw["plan"] = plan
    return raw


def snap(*rows):
    return parse_snapshot(json.dumps({"schemaVersion": 1, "accounts": list(rows)}))


# ---------- plan from cswap's JSON ----------

@pytest.mark.parametrize("raw,label,kind", [
    ({"label": "Ultra", "tier": "default_claude_max_20x", "expired": False}, "Ultra", "ultra"),
    ({"label": "Max 5x", "expired": False}, "Max", "max"),             # the plans are Free, Pro, Max and Ultra:
    ({"label": "Max 10x"}, "Max", "max"),                              # a usage multiplier is not part of the name
    ({"label": "Max 20x"}, "Ultra", "ultra"),
    ({"label": "Max", "tier": "default_claude_max_20x"}, "Ultra", "ultra"),
    ({"label": "Max", "tier": "default_claude_max_5x"}, "Max", "max"),
    ({"label": "Team 5x"}, "Team", "team"),
    ({"label": "Pro", "billingType": "apple_subscription"}, "Pro", "pro"),
    ({"label": "Team"}, "Team", "team"),
    ({"label": "Free"}, "Free", "free"),
    ({"label": "Pro", "expired": True}, "Free (lapsed)", "lapsed"),
    ({"label": "Galaxy"}, "Galaxy", "other"),
])
def test_parse_plan(raw, label, kind):
    plan = parse_plan(raw)
    assert (plan.label, plan.kind) == (label, kind)


@pytest.mark.parametrize("raw", [None, "Pro", {}, {"label": ""}, {"label": 5}])
def test_parse_plan_missing(raw):
    assert parse_plan(raw) is None


def test_cswap_plan_wins_over_the_saved_profile(tmp_path):
    configs = tmp_path / ".claude-swap-backup" / "configs"
    configs.mkdir(parents=True)
    oauth = {"emailAddress": "ultra@example.com", "organizationType": "claude_max",
             "organizationRateLimitTier": "default_claude_max_20x"}
    (configs / ".claude-config-6-ultra@example.com.json").write_text(json.dumps({"oauthAccount": oauth}), encoding="utf-8")
    without = cswap_profile.enrich(snap(row(6, "ultra")), home=tmp_path).accounts[0]
    assert without.plan is None                                  # the plan is cswap's to say, never guessed
    with_plan = cswap_profile.enrich(snap(row(6, "ultra", plan={"label": "Ultra"})), home=tmp_path).accounts[0]
    assert with_plan.plan.label == "Ultra" and with_plan.plan.kind == "ultra"


def test_paused_and_threshold_come_from_the_json(tmp_path):
    rows = (row(2, "a", disabled=True, threshold=72.5), row(3, "b"))
    a, b = (acct.settings for acct in cswap_profile.enrich(snap(*rows), home=tmp_path).accounts)
    assert (a.disabled, a.threshold, a.threshold_overridden) == (True, 72.5, True)
    assert (b.disabled, b.threshold, b.threshold_overridden) == (False, cswap_profile.DEFAULT_THRESHOLD, False)


# ---------- Ultra: no 5-hour window ----------

def test_ultra_is_judged_on_its_weekly_window():
    s = snap(row(6, "ultra", active=True, no_five=True, seven=96), row(2, "pro", five=10))
    d = auto_rule.decide(s, NOW, auto_rule.Policy(level=95), None)
    assert (d.action, d.target.name) == ("switch", "pro")
    assert auto_rule.switch_message(d, auto_rule.Policy(level=95)).endswith("96% of its 7-day limit.")


def test_ultra_with_room_is_a_valid_target():
    s = snap(row(2, "pro", active=True, five=97), row(6, "ultra", no_five=True, seven=30))
    assert auto_rule.decide(s, NOW, auto_rule.Policy(level=95), None).target.name == "ultra"


def test_null_usage_figures_are_dropped():
    raw = row(2, "a")
    raw["usage"]["fiveHour"]["pct"] = None
    acct = parse_snapshot(json.dumps({"accounts": [raw]})).accounts[0]
    assert [w.label for w in acct.windows] == ["7d"]


# ---------- version helpers ----------

@pytest.mark.parametrize("text,parsed", [("cswap 1.4.0", (1, 4, 0)), ("1.10.2rc1", (1, 10, 2)), ("", None), (None, None)])
def test_parse_version(text, parsed):
    assert cv.parse_version(text) == parsed


def test_version_comparisons():
    assert cv.is_newer("1.10.0", "1.9.9") and not cv.is_newer("1.4.0", "1.4.0") and not cv.is_newer(None, "1.0.0")
    assert cv.older_than("1.3.9", cv.MIN_VERSION) and not cv.older_than("1.4.0", cv.MIN_VERSION)
    assert not cv.older_than(None, "1.3.0")


def test_installed_version_from_cswap(monkeypatch):
    class Proc:
        stdout, stderr = "cswap 1.4.0\n", ""

    monkeypatch.setattr(cv, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(cv.subprocess, "run", lambda *a, **k: Proc())
    assert cv.installed_version() == "1.4.0"
    monkeypatch.setattr(cv.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("gone")))
    assert cv.installed_version() is None


# ---------- the app: reads the version, never updates cswap ----------

tk = pytest.importorskip("tkinter")
UPDATES_SECTION = 5


@pytest.fixture
def make_app(tmp_path, monkeypatch):
    from app_window import FoxUsageSwapApp, Services
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")
    created = []

    def build(version, rows=None):
        try:
            root = tk.Tk()
        except tk.TclError:
            pytest.skip("no display")
        root.withdraw()
        state = {"version": version, "reads": 0}

        def read():
            state["reads"] += 1
            return state["version"]

        def load():
            return snap(*(rows or (row(2, "a", active=True), row(3, "b"))))

        app = FoxUsageSwapApp(root, Services(load=load, settings_path=tmp_path / "s.json", history_path=tmp_path / "h.jsonl",
                                         tray=False, system_features=False, versions=read))
        app.state = state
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


def test_the_installed_version_is_read_once_and_nothing_is_updated(make_app):
    app = make_app("1.4.0")
    pump(app, lambda: app.cswap_version == "1.4.0")
    assert app.state["reads"] == 1
    assert not hasattr(app, "update_available") and not hasattr(app, "_start_upgrade")
    assert not hasattr(cv, "latest_version") and not hasattr(cv, "start_upgrade")


def test_a_too_old_cswap_shows_a_notice_without_a_button(make_app):
    app = make_app("1.3.9")
    pump(app, lambda: app.cswap_version == "1.3.9")
    notice = next(n for n in app._notices() if "too old" in n.text)
    assert not notice.action and cv.UPGRADE_HINT in notice.text


def test_settings_has_no_row_or_buttons_for_the_account_tool(make_app):
    app = make_app("1.4.0")
    pump(app, lambda: app.cswap_version == "1.4.0")
    app.open_settings(section=UPDATES_SECTION)
    c = app.settings_dialog.canvas
    tags = {tag for i in c.find_all() for tag in c.gettags(i)}
    shown = " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text").lower()
    assert not {"check-cswap", "update-cswap"} & tags
    assert "cswap" not in shown and "claude-swap" not in shown and "fox usage swap" in shown
    app.settings_dialog.destroy()


def test_an_unreadable_version_is_not_called_too_old(make_app):
    app = make_app(None)
    pump(app, lambda: app.state["reads"] == 1)
    for _ in range(10):
        app.root.update()
        time.sleep(0.01)
    assert app.cswap_version is None and not app.cswap_too_old()
    assert not any("too old" in n.text for n in app._notices())
