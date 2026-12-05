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


UPDATES_SECTION = 5


def write_cache(path, timestamp, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"timestamp": timestamp, "data": data}), encoding="utf-8")


def test_latest_version_prefers_cswaps_own_cache(tmp_path):
    now = time.time()
    write_cache(cv.cswap_cache_path(tmp_path), now - 3600, "1.5.0")
    asked = []
    found = cv.latest_version(home=tmp_path, own_cache=tmp_path / "own.json", now=now,
                              ask_pypi=lambda: asked.append(1) or "9.9.9")
    assert found == "1.5.0" and asked == []


def test_latest_version_asks_pypi_once_a_day_when_cswaps_cache_is_stale(tmp_path):
    now = time.time()
    write_cache(cv.cswap_cache_path(tmp_path), now - 10 * 86400, "1.0.0")
    asked = []
    pypi = lambda: asked.append(1) or "1.6.0"  # noqa: E731
    own = tmp_path / "own.json"
    assert cv.latest_version(home=tmp_path, own_cache=own, now=now, ask_pypi=pypi) == "1.6.0"
    assert cv.latest_version(home=tmp_path, own_cache=own, now=now + 60, ask_pypi=pypi) == "1.6.0"
    assert asked == [1]                                           # second call used the app's own cache
    assert cv.latest_version(home=tmp_path, own_cache=own, now=now + 60, ask_pypi=pypi, force=True) == "1.6.0"
    assert asked == [1, 1]                                        # "Check for updates" always asks


def test_failed_lookup_waits_a_day_and_falls_back(tmp_path):
    now = time.time()
    own = tmp_path / "own.json"
    assert cv.latest_version(home=tmp_path, own_cache=own, now=now, ask_pypi=lambda: None) is None
    assert cv.latest_version(home=tmp_path, own_cache=own, now=now + 5, ask_pypi=lambda: "2.0.0") is None
    write_cache(cv.cswap_cache_path(tmp_path), now, "1.4.0")
    assert cv.latest_version(home=tmp_path, own_cache=own, now=now, ask_pypi=lambda: None, force=True) == "1.4.0"


def test_upgrade_command_uses_the_script(monkeypatch):
    cmd = cv.upgrade_command(("uv", r"C:\u\uv.exe"), r"C:\b\cswap.exe")
    assert cmd[cmd.index("-File") + 1].endswith("cswap_upgrade.ps1")
    assert cmd[cmd.index("-Tool") + 1] == "uv" and cmd[cmd.index("-ToolPath") + 1] == r"C:\u\uv.exe"
    monkeypatch.setattr(cv, "upgrade_tool", lambda: None)
    with pytest.raises(cv.CswapError):
        cv.start_upgrade()


def test_installed_version_from_cswap(monkeypatch):
    class Proc:
        stdout, stderr = "cswap 1.4.0\n", ""

    monkeypatch.setattr(cv, "find_cswap", lambda: "cswap.exe")
    monkeypatch.setattr(cv.subprocess, "run", lambda *a, **k: Proc())
    assert cv.installed_version() == "1.4.0"
    monkeypatch.setattr(cv.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("gone")))
    assert cv.installed_version() is None


# ---------- the app: check and update ----------

tk = pytest.importorskip("tkinter")


class FakeConsole:
    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode


@pytest.fixture
def make_app(tmp_path, monkeypatch):
    from app_window import FoxUsageSwapApp, Services
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")
    created = []

    def build(versions, rows=None):
        try:
            root = tk.Tk()
        except tk.TclError:
            pytest.skip("no display")
        root.withdraw()
        state = {"versions": versions, "checks": [], "loads": 0, "consoles": []}

        def check(force):
            state["checks"].append(force)
            return state["versions"]

        def load():
            state["loads"] += 1
            return snap(*(rows or (row(2, "a", active=True), row(3, "b"))))

        def start_upgrade():
            state["consoles"].append(FakeConsole())
            return state["consoles"][-1]

        app = FoxUsageSwapApp(root, Services(load=load, settings_path=tmp_path / "s.json", history_path=tmp_path / "h.jsonl",
                                         tray=False, system_features=False, versions=check, start_upgrade=start_upgrade))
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


def toast_text(app):
    c = app.toast.canvas
    return " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")


def test_update_notice_and_update_flow_pauses_cswap_calls(make_app):
    app = make_app(("1.4.0", "1.5.0"))
    pump(app, lambda: app.snapshot is not None and app.cswap_latest == "1.5.0")
    notice = next(n for n in app._notices() if n.action == "Update")
    assert "1.5.0 is available (you have 1.4.0)" in notice.text
    notice.command()
    dialog = [w for w in app.root.winfo_children() if w.winfo_class() == "Toplevel" and hasattr(w, "_confirm")][-1]
    dialog._confirm()
    assert app._upgrading() and len(app.state["consoles"]) == 1
    loads = app.state["loads"]
    app.refresh()                                                  # paused while cswap is being replaced
    assert app.state["loads"] == loads and app.status == "Updating cswap…"
    app.state["versions"] = ("1.5.0", "1.5.0")
    app.state["consoles"][0].returncode = 0
    pump(app, lambda: app.cswap_version == "1.5.0" and app.state["loads"] > loads)
    assert not app.update_available() and not any(n.action == "Update" for n in app._notices())


def test_check_for_updates_button_reports_the_result(make_app):
    app = make_app(("1.4.0", "1.4.0"))
    pump(app, lambda: app.cswap_version == "1.4.0")
    app.open_settings()
    app.settings_dialog._change("check_cswap", None)
    pump(app, lambda: not app.version_checking and app.state["checks"][-1] is True)
    assert "1.4.0 is the newest version" in toast_text(app)
    from ui_settings import version_caption
    assert version_caption(app.settings_state()) == "1.4.0 · up to date"
    app.settings_dialog.destroy()


def test_settings_row_offers_update_when_newer(make_app):
    app = make_app(("1.4.0", "1.6.0"))
    pump(app, lambda: app.cswap_latest == "1.6.0")
    app.open_settings(section=UPDATES_SECTION)
    texts = [app.settings_dialog.canvas.itemcget(i, "text") for i in app.settings_dialog.canvas.find_all()
             if app.settings_dialog.canvas.type(i) == "text"]
    assert "Update to 1.6.0" in texts and "1.4.0 installed · 1.6.0 available" in texts
    app.settings_dialog.destroy()


def test_tray_check_and_unreadable_version(make_app):
    app = make_app((None, None))
    pump(app, lambda: app.version_checked_at is not None)
    app._handle_tray(("check_updates",))
    pump(app, lambda: app.state["checks"][-1] is True and not app.version_checking)
    assert "Could not run cswap" in toast_text(app) and not app.update_available()
