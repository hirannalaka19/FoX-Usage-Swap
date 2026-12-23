"""Gemini accounts: reading store records (without keeping tokens), the loader,
switching, and how the window lists and filters them next to the Claude accounts.

No test touches the real store, Google or ~/.gemini: conftest reports Antigravity
as not installed and points the store IO at a temp folder; loaders are injected."""

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import antigravity_data as ag  # noqa: E402
import view  # noqa: E402
from antigravity_data import AgState, AmError, Host  # noqa: E402
from gemini_api import Renewed  # noqa: E402

NOW = datetime.now(timezone.utc)
SECRET = "ya29.secret-access-token"


def iso(delta: timedelta) -> str:
    return (NOW + delta).isoformat().replace("+00:00", "Z")


def raw_account(name="design", *, ident=None, tier="PRO", five_left=0.66, week_left=0.82, models=None, **extra):
    models = models if models is not None else [
        {"name": "gemini-4-hydrogen-high", "display_name": "Gemini 4 Hydrogen (High)", "percentage": 80,
         "reset_time": iso(timedelta(hours=2))},
        {"name": "gemini-4-hydrogen-tiered-high", "display_name": "Gemini 4 Hydrogen (High)", "percentage": 60,
         "reset_time": iso(timedelta(hours=1))},
        {"name": "gemini-3-flash", "display_name": "Gemini 3 Flash", "percentage": 100, "reset_time": ""},
        {"name": "claude-opus-5-5-disabled", "display_name": "Claude Opus 5.5", "percentage": 100, "reset_time": ""},
        {"name": "tab_flash_lite_preview", "display_name": None, "percentage": 100, "reset_time": ""},
    ]
    return {
        "id": ident or f"id-{name}", "email": f"{name}@example.com", "name": name.title(), "priority": 50,
        "token": {"access_token": SECRET, "refresh_token": "1//secret-refresh", "id_token": "secret-id"},
        "device_profile": {"machine_id": "secret-machine"},
        "quota": {"subscription_tier": tier, "raw_tier": "g1-pro-tier", "is_forbidden": False,
                  "last_updated": int(NOW.timestamp()) - 60, "models": models,
                  "quota_groups": [{"display_name": "Gemini Models", "buckets": [
                      {"bucket_id": "gemini-weekly", "window": "weekly", "remaining_fraction": week_left,
                       "reset_time": iso(timedelta(days=4))},
                      {"bucket_id": "gemini-5h", "window": "5h", "remaining_fraction": five_left,
                       "reset_time": iso(timedelta(hours=2))},
                  ]}]},
        "tags": [], "disabled": False, "banned": False, "validation_blocked": False, **extra,
    }


CURRENT = """\
╭───────────────────────────┬─────────────────────┬──────────────────┬─────────────────────────────────────────────╮
│ Target Host               ┆ Active Account      ┆ Running          ┆ Description                                 │
╞═══════════════════════════╪═════════════════════╪══════════════════╪═════════════════════════════════════════════╡
│ Antigravity App (Classic) ┆ design@example.com  ┆ 🟢 Yes (v2.38.0) ┆ Official Desktop App (Target: app)          │
├╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┤
│ Antigravity IDE           ┆ -                   ┆ ⚪ No            ┆ VSCode-based IDE (Target: ide)              │
├╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┤
│ Antigravity Plugin (ACP)  ┆ -                   ┆ ⚪ No            ┆ IDE Plugin Daemon (Target: plugin)          │
├╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┼╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌┤
│ Antigravity CLI (agy)     ┆ research@exam       ┆ 🟢 Ready         ┆ Standalone Terminal CLI (Target: cli / agy) │
│                           ┆ ple.com             ┆                  ┆                                             │
╰───────────────────────────┴─────────────────────┴──────────────────┴─────────────────────────────────────────────╯
"""


REAL_OPEN_ANTIGRAVITY = ag.open_antigravity       # before conftest's guard replaces it


def state_of(*raws, current=CURRENT, error=None) -> AgState:
    hosts = ag.parse_hosts(current)
    return AgState(ag.with_hosts(ag.parse_accounts(json.dumps(list(raws))), hosts), hosts, NOW, error)


# ---------- reading am list --json ----------

def test_tokens_and_device_data_are_never_kept():
    accounts = ag.parse_accounts(json.dumps([raw_account()]))
    kept = repr(accounts)
    assert "secret" not in kept and SECRET not in kept and "token" not in kept


def test_account_fields_plan_and_quota_windows():
    (a,) = ag.parse_accounts(json.dumps([raw_account(five_left=0.66, week_left=0.82)]))
    assert (a.id, a.email, a.name, a.plan.label, a.plan.kind) == ("id-design", "design@example.com", "Design", "Pro", "gemini_pro")
    assert [(w.kind, w.label, w.pct) for w in a.windows] == [("five_hour", "5-hour", 34.0), ("seven_day", "Weekly", 18.0)]
    assert a.windows[0].resets_at is not None and a.blocked is None and a.updated_at is not None


def test_models_split_into_usable_and_not_on_the_plan():
    (a,) = ag.parse_accounts(json.dumps([raw_account()]))
    assert [m.name for m in a.usable_models] == ["Gemini 3 Flash", "Gemini 4 Hydrogen (High)"]
    assert [m.name for m in a.other_models] == ["Claude Opus 5.5"]       # "-disabled" models
    high = a.usable_models[1]
    assert high.pct_left == 60.0                    # variants with one shown name: the lowest quota counts


def test_internal_models_without_a_shown_name_are_left_out():
    (a,) = ag.parse_accounts(json.dumps([raw_account()]))
    assert all("tab" not in m.name for m in a.models) and len(a.models) == 3


@pytest.mark.parametrize("tier, label, kind", [("FREE", "Free", "gemini_free"), ("PRO", "Pro", "gemini_pro"),
                                                ("ULTRA", "Ultra", "gemini_ultra"),
                                                ("enterprise", "Enterprise", "gemini_other")])
def test_tiers_become_plan_names(tier, label, kind):
    plan = ag.parse_plan(tier)
    assert (plan.label, plan.kind) == (label, kind)


def test_blocked_accounts_say_why():
    forbidden = raw_account("a")
    forbidden["quota"]["is_forbidden"] = True
    (one, two) = ag.parse_accounts(json.dumps([forbidden, raw_account("b", disabled=True)]))
    assert "403" in one.blocked and "Disabled" in two.blocked


def test_bad_rows_are_skipped_and_bad_json_says_nothing_of_its_content():
    accounts = ag.parse_accounts(json.dumps([{"email": "no-id@example.com"}, "x", raw_account()]))
    assert [a.name for a in accounts] == ["Design"]
    with pytest.raises(AmError) as err:
        ag.parse_accounts('{"token": "' + SECRET + '"')
    assert SECRET not in str(err.value)


def test_odd_records_do_not_hide_the_others():
    odd = raw_account("odd")
    odd["quota"]["last_updated"] = 10 ** 30            # far out of range
    millis = raw_account("millis")
    millis["quota"]["last_updated"] = int(NOW.timestamp() * 1000)
    weird = raw_account("weird")
    weird["name"] = 42
    accounts = ag.parse_accounts(json.dumps([odd, millis, weird, raw_account("design")]))
    assert [a.email for a in accounts] == ["odd@example.com", "millis@example.com", "weird@example.com",
                                           "design@example.com"]
    assert accounts[0].updated_at is None and abs((accounts[1].updated_at - NOW).total_seconds()) < 2
    assert accounts[2].name == "weird"


def test_the_same_email_in_other_case_is_one_account():
    upper = raw_account("design", ident="second")
    upper["email"] = "DESIGN@example.com"
    accounts = ag.parse_accounts(json.dumps([raw_account("design"), upper]))
    assert [a.id for a in accounts] == ["id-design"]


def test_missing_quota_gives_an_account_without_windows():
    raw = raw_account()
    del raw["quota"]
    (a,) = ag.parse_accounts(json.dumps([raw]))
    assert a.windows == () and a.models == () and a.plan is None


# ---------- reading am current ----------

def test_hosts_are_read_from_the_table_including_wrapped_cells():
    hosts = ag.parse_hosts(CURRENT)
    assert [(h.target, h.short, h.email, h.running, h.ready) for h in hosts] == [
        ("app", "App", "design@example.com", True, True),
        ("ide", "IDE", None, False, False),
        ("plugin", "Plugin", None, False, False),
        ("cli", "CLI", "research@example.com", False, True),
    ]


def test_unknown_text_gives_no_hosts():
    assert ag.parse_hosts("am: something went wrong\n") == ()


def test_not_ready_is_not_ready():
    table = CURRENT.replace("🟢 Ready        ", "⚪ Not ready    ")
    cli = ag.parse_hosts(table)[-1]
    assert cli.target == "cli" and not cli.ready and not cli.running


def test_in_use_prefers_a_running_program():
    state = state_of(raw_account("design"), raw_account("research"))
    assert state.current_host().target == "app" and state.in_use().name == "Design"
    assert state.by_email("RESEARCH@example.com").hosts == ("cli",)
    assert [h.target for h in state.hosts_of(state.in_use())] == ["app"]


def test_an_account_the_manager_does_not_have_is_reported():
    state = state_of(raw_account("research"))
    assert state.in_use() is None and state.unmanaged_email() == "design@example.com"


# ---------- the store-backed loader (no Antigravity Manager) ----------

def account_record(name="design", **extra):
    rec = raw_account(name, **extra)
    rec["token"] = {"refresh_token": f"refresh-{name}", "access_token": "a", "token_type": "Bearer"}
    return rec


def make_loader(records, *, active="design@example.com", app="design@example.com", running=True, refresh=None,
                fail=False, calls=None, clock=None, unified=False):
    def do_refresh(record):
        if calls is not None:
            calls.append(record["email"])
        if fail:
            raise ag.gemini_api.GeminiApiError("Google is down")
        return refresh if refresh is not None else {"subscription_tier": "ultra", "raw_tier": "g1-ultra-tier",
                                                    "is_forbidden": False, "quota_groups": [], "models": []}
    return ag.Loader(records=lambda: [dict(r) for r in records], active=lambda: active, app_active=lambda: app,
                     unified=lambda: unified,
                     running=lambda: running, refresh=do_refresh, save_quota=lambda e, q: None,
                     installed=lambda: True, clock=clock or (lambda: 0.0))


def test_loader_is_off_when_antigravity_is_not_installed():
    assert ag.Loader()() is None                    # conftest: antigravity_installed() is False


def test_the_card_shows_the_account_the_antigravity_app_uses_not_the_clis():
    loader = make_loader([account_record("design"), account_record("research")], active="research@example.com",
                         app="design@example.com", running=False)
    state = loader()
    assert [(h.target, h.email) for h in state.hosts] == [("app", "design@example.com"),
                                                           ("cli", "research@example.com")]
    assert state.current_host().target == "app" and state.in_use().name == "Design"
    assert state.by_email("research@example.com").hosts == ("cli",)


def test_with_a_unified_session_the_old_dot_gemini_login_is_not_shown():
    state = make_loader([account_record("design"), account_record("research")], active="research@example.com",
                        app="design@example.com", unified=True)()
    assert [(h.target, h.email) for h in state.hosts] == [("app", "design@example.com")]
    assert state.in_use().name == "Design" and state.by_email("research@example.com").hosts == ()


def app_only_app(make_app, monkeypatch, running):
    """Only the Antigravity app is signed in (design); `running` is what the open-check answers."""
    calls, opened = [], []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append((acct.id, target)))
    monkeypatch.setattr(ag, "open_antigravity", lambda: opened.append(True))
    monkeypatch.setattr(ag.gemini_store, "antigravity_running", lambda: running[0])
    hosts = ag._hosts_for("design@example.com", None, running[0])
    accounts = ag.parse_accounts(json.dumps([raw_account("design"), raw_account("research")]))
    app = ag_app(make_app, state=AgState(ag.with_hosts(accounts, hosts), hosts, NOW))
    return app, calls, opened


def test_a_switch_asks_to_close_antigravity_and_asks_again_until_it_is_closed(make_app, monkeypatch):
    running = [True]
    app, calls, opened = app_only_app(make_app, monkeypatch, running)
    research = app.antigravity.by_email("research@example.com")
    app._open_ag_menu(research, 100, 100)
    labels, menu = menu_labels(app)
    assert "Switch to this account" in labels
    menu.destroy()
    app._ask_ag_switch(research)
    (dialog,) = base.dialogs(app)
    assert "Close Antigravity" in dialog_text(dialog) and calls == []
    dialog._confirm()                                   # pressed "Switch now" with Antigravity still open
    (dialog,) = base.dialogs(app)
    assert "still open" in dialog_text(dialog) and calls == []
    running[0] = False                                  # the user closed it
    dialog._confirm()
    base_pump(app, lambda: calls and not app.ag_switching)
    assert calls == [("id-research", "app")] and opened == [True]
    assert "Antigravity now uses Research" in base.toast_text(app)


def test_with_antigravity_closed_a_switch_happens_at_once_and_does_not_open_it(make_app, monkeypatch):
    app, calls, opened = app_only_app(make_app, monkeypatch, [False])
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    base_pump(app, lambda: calls and not app.ag_switching)
    assert calls == [("id-research", "app")] and opened == [] and base.dialogs(app) == []


def test_a_switch_is_not_written_if_antigravity_opened_again_meanwhile(make_app, monkeypatch):
    running = [False]
    app, calls, _opened = app_only_app(make_app, monkeypatch, running)
    running[0] = True                                   # opened between the check and the write
    app._ag_switch_now(app.antigravity.by_email("research@example.com"))
    base_pump(app, lambda: not app.ag_switching)
    assert calls == [] and "close it" in base.toast_text(app).lower()


def follows_login(monkeypatch, followed):
    """An Antigravity that follows a changed login; `followed` is what its log shows after a switch."""
    waits = []
    live = app_antigravity.antigravity_live
    monkeypatch.setattr(live, "follows_login", lambda: True)
    monkeypatch.setattr(live, "followed", lambda since: waits.append(since) or followed)
    return waits


def test_an_open_antigravity_is_switched_without_closing_it(make_app, monkeypatch):
    app, _calls, _opened = app_only_app(make_app, monkeypatch, [True])
    waits, events = follows_login(monkeypatch, True), []
    monkeypatch.setattr(ag, "switch", lambda acct, target: events.append((acct.id, target)))
    monkeypatch.setattr(ag, "open_antigravity", lambda: events.append("to the front"))
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    base_pump(app, lambda: events and not app.ag_switching)
    assert events == [("id-research", "app"), "to the front"]      # its focus makes it take the login
    assert len(waits) == 1 and base.dialogs(app) == []
    assert "Antigravity now uses Research" in base.toast_text(app)


def test_if_an_open_antigravity_does_not_react_fox_says_what_to_do(make_app, monkeypatch):
    running = [True]
    app, calls, opened = app_only_app(make_app, monkeypatch, running)
    follows_login(monkeypatch, False)
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    base_pump(app, lambda: base.dialogs(app) and not app.ag_switching)
    (dialog,) = base.dialogs(app)
    text = dialog_text(dialog)
    assert "research@example.com" in text and "Click" in text and "Open again" in text
    assert "now uses" not in base.toast_text(app)                  # not claimed, it was not seen
    dialog._confirm()                                              # "Open again" while it is still open
    (dialog,) = base.dialogs(app)
    assert "still open" in dialog_text(dialog) and len(calls) == 1
    running[0] = False
    dialog._confirm()
    base_pump(app, lambda: len(calls) == 2 and not app.ag_switching)
    assert opened == [True, True] and "Antigravity now uses Research" in base.toast_text(app)


def test_a_switch_says_when_antigravity_may_ask_for_one_more_sign_in(make_app, monkeypatch):
    app, _calls, _opened = app_only_app(make_app, monkeypatch, [False])
    monkeypatch.setattr(ag, "switch", lambda acct, target: True)
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    base_pump(app, lambda: not app.ag_switching)
    assert "may ask Research to sign in once" in base.toast_text(app)


def test_without_an_app_login_the_clis_account_is_in_use():
    state = make_loader([account_record("design"), account_record("research")], active="research@example.com",
                        app=None)()
    assert [h.target for h in state.hosts] == ["cli"] and state.in_use().name == "Research"


def test_loader_reads_the_store_and_marks_the_account_in_use():
    state = make_loader([account_record("design"), account_record("research")])()
    assert [a.name for a in state.accounts] == ["Design", "Research"]
    assert state.in_use().name == "Design" and state.current_host().running and state.error is None


def test_loader_refreshes_quota_at_most_every_few_minutes():
    calls, clock = [], [1000.0]
    loader = make_loader([account_record("design")], calls=calls, clock=lambda: clock[0])
    loader()
    assert calls == ["design@example.com"]          # refreshed on the first read
    clock[0] += 60
    loader()
    assert calls == ["design@example.com"]          # too soon: not again
    clock[0] += ag.QUOTA_REFRESH_S
    loader()
    assert calls == ["design@example.com", "design@example.com"]


def test_a_failed_quota_refresh_still_shows_the_saved_quota():
    state = make_loader([account_record("design")], fail=True)()
    assert len(state.accounts) == 1 and "last known" in state.error
    import error_log
    logged = error_log.log_path().read_text(encoding="utf-8")
    assert "Gemini quota refresh failed for de…@example.com: Google is down" in logged
    assert "design@example.com" not in logged                      # the log keeps only a hint of the email


def test_switch_refreshes_the_login_and_writes_it():
    applied = {}
    (a,) = ag.parse_accounts(json.dumps([account_record("design")]))
    ag.switch(a, "all",
              refresh_token=lambda saved: Renewed("fresh-access", 3600),
              record_for=lambda e: {"token": {"refresh_token": "r"}},
              apply=lambda email, token, exp: applied.update(email=email, token=token))
    assert applied == {"email": "design@example.com", "token": "fresh-access"}
    with pytest.raises(AmError):
        ag.switch(a, "everything")


def test_an_app_switch_writes_antigravitys_login_with_a_login_google_accepts():
    written, adopted = {}, []
    (a,) = ag.parse_accounts(json.dumps([account_record("design")]))
    record = {"email": "design@example.com", "token": {"refresh_token": "dead"},
              "other_logins": [{"refresh_token": "works"}]}

    def refresh(saved):
        if saved == "dead":
            raise ag.gemini_api.GeminiApiError("Google would not refresh this account's login (invalid_grant)")
        return Renewed("fresh-access", 3599)
    ag.switch(a, "app", refresh_token=refresh, record_for=lambda e: record,
              candidates=lambda r: [r["token"], *r["other_logins"]], adopt=lambda e, t: adopted.append(t),
              apply_app=lambda email, access, refresh_token, expires: written.update(
                  email=email, access=access, refresh=refresh_token, expires=expires))
    assert written == {"email": "design@example.com", "access": "fresh-access", "refresh": "works", "expires": 3599}
    assert adopted == [{"refresh_token": "works"}]


def switch_with_scopes(scopes):
    """An app switch of an account with one login per entry of `scopes` ({refresh token: scope Google
    reports}); returns (the refresh token written, the logins adopted, what switch() answers)."""
    written, adopted = [], []
    (a,) = ag.parse_accounts(json.dumps([account_record("design")]))
    logins = [{"refresh_token": name} for name in scopes]
    answer = ag.switch(a, "app", refresh_token=lambda saved: Renewed("access", 3599, scopes[saved]),
                       record_for=lambda e: {"email": e}, candidates=lambda r: logins,
                       adopt=lambda e, t: adopted.append(t["refresh_token"]),
                       apply_app=lambda email, access, refresh, expires: written.append(refresh))
    return written, adopted, answer


BASIC = "openid https://www.googleapis.com/auth/cloud-platform"
FULL = f"{BASIC} {ag.gemini_api.AICODE_SCOPE}"


def test_an_app_switch_prefers_the_login_with_every_permission_antigravity_asks_for():
    # Antigravity signs an account out to renew a login without it, so a complete one is used first.
    assert switch_with_scopes({"older": BASIC, "complete": FULL}) == (["complete"], ["complete"], False)
    assert switch_with_scopes({"complete": FULL, "older": BASIC}) == (["complete"], [], False)


def test_an_app_switch_reports_when_no_login_has_every_permission():
    assert switch_with_scopes({"older": BASIC, "oldest": BASIC}) == (["older"], [], True)
    assert switch_with_scopes({"unreported": ""}) == (["unreported"], [], False)      # not known: not claimed


def test_an_app_switch_that_windows_refuses_is_reported():
    (a,) = ag.parse_accounts(json.dumps([account_record("design")]))

    def refuse(*_args):
        raise ag.antigravity_login.AppLoginError("Antigravity's login did not change; it was left as it was.")
    with pytest.raises(AmError, match="left as it was"):
        ag.switch(a, "app", refresh_token=lambda s: Renewed("x", 60), record_for=lambda e: {"token": {"refresh_token": "r"}},
                  candidates=lambda r: [r["token"]], adopt=lambda e, t: None, apply_app=refuse)


def test_switch_without_a_saved_login_is_refused():
    (a,) = ag.parse_accounts(json.dumps([raw_account("design")]))      # no token in the record
    with pytest.raises(AmError, match="saved login"):
        ag.switch(a, "all", record_for=lambda e: {"email": e})


# ---------- list helpers ----------

def test_search_and_sort():
    hosts = (Host("app", "Antigravity App", "design@example.com", True, True),)
    raws = [raw_account("design", five_left=0.2), raw_account("research", five_left=0.9),
            raw_account("alpha", five_left=0.5)]
    accounts = list(ag.with_hosts(ag.parse_accounts(json.dumps(raws)), hosts))
    assert view.matches_text("pro antigravity", "Design", "design@example.com", "Pro", "antigravity")
    assert not view.matches_text("ultra", "Design", "design@example.com", "Pro")
    assert [a.name for a in view.sort_ag(accounts, "name", NOW)] == ["Design", "Alpha", "Research"]
    assert [a.name for a in view.sort_ag(accounts, "room", NOW)] == ["Design", "Research", "Alpha"]
    assert [a.name for a in view.sort_ag(accounts, "custom", NOW)] == ["Design", "Research", "Alpha"]


# ---------- the window ----------

tk = pytest.importorskip("tkinter")

import app_antigravity  # noqa: E402
import test_app_window as base  # noqa: E402
from ui_ag_card import AntigravityCard, AntigravityRow, hosts_text, uses  # noqa: E402

make_app = base.make_app


def ag_app(make_app, state=None, **kwargs):
    state = state or state_of(raw_account("design"), raw_account("research", five_left=0.1))
    app = make_app(load_antigravity=lambda: state, **kwargs)
    base_pump(app, lambda: app.antigravity is not None and not app.ag_loading)
    return app


def dialog_text(dialog):
    c = dialog.canvas
    return " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")


def summary_text(app):
    c = app.summary
    return " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")


def toolbar_tags(app):
    return {tag for i in app.toolbar.find_all() for tag in app.toolbar.gettags(i)}


def test_no_antigravity_without_the_manager(make_app):
    app = make_app()
    assert app.antigravity is None and app.ag_shown == [] and "GEMINI" not in summary_text(app)
    assert "provider_all" not in toolbar_tags(app)


def test_both_lists_show_with_the_account_in_use_of_each(make_app):
    app = ag_app(make_app)
    assert [a.name for a in app.shown] == ["personal", "work", "team"]
    assert [a.name for a in app.ag_shown] == ["Design", "Research"]
    assert all(isinstance(app.rows[a.key], AntigravityCard) for a in app.ag_shown)
    text = summary_text(app)
    assert text.startswith("IN USE NOW VSCode personal@example.com auto off")            # Claude on the left
    assert "Next  › work@example.com" in text                                            # emails, not names
    assert "Antigravity design@example.com PRO auto off" in text and "No better account now" in text   # Gemini
    assert all(app.summary.find_withtag(tag) for tag in ("best", "auto", "agnow"))
    assert {"provider_all", "provider_claude", "provider_gemini"} <= toolbar_tags(app) and not app.errors


def test_the_filter_shows_one_kind_of_account(make_app):
    app = ag_app(make_app)
    app._set_provider("gemini")
    assert app.shown == [] and [a.name for a in app.ag_shown] == ["Design", "Research"]
    assert app.add_button.label == "Add Gemini account" and len([k for k in app.rows if isinstance(k, str)]) == 2
    app._set_provider("claude")
    assert app.ag_shown == [] and len(app.shown) == 3 and all(isinstance(k, int) for k in app.rows)
    assert app.add_button.label == "Add Claude account"
    assert "Antigravity design@example.com" in summary_text(app)   # the summary always shows both
    assert app.settings.provider == "claude"


def test_focus_view_shows_the_antigravity_account_in_use_too(make_app):
    app = ag_app(make_app, view="focus")
    assert [a.name for a in app.shown] == ["personal"] and [a.name for a in app.ag_shown] == ["Design"]


def test_search_reaches_antigravity_accounts(make_app):
    app = ag_app(make_app)
    app.query = "research"
    app._render()
    assert app.shown == [] and [a.name for a in app.ag_shown] == ["Research"]
    assert app.message.winfo_manager() == ""                # no "No match" while an account matches


def test_compact_rows_for_antigravity(make_app):
    app = ag_app(make_app)
    app.apply_setting("compact", True)
    assert all(isinstance(app.rows[a.key], AntigravityRow) for a in app.ag_shown) and not app.errors


def test_models_open_and_close_per_account(make_app):
    app = ag_app(make_app)
    design = app.ag_shown[0]
    closed = app.rows[design.key].winfo_reqheight()
    app._toggle_ag_details(design)
    assert app.settings.is_expanded(design.key) and app.rows[design.key].winfo_reqheight() > closed
    card = app.rows[design.key]
    texts = " ".join(card.itemcget(i, "text") for i in card.find_all() if card.type(i) == "text")
    assert "Gemini 4 Hydrogen (High)" in texts and "NOT ON THIS PLAN" in texts and "Claude Opus 5.5" in texts


def test_a_switch_signs_antigravity_in_with_the_account(make_app, monkeypatch):
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append((acct.id, target)))
    state = state_of(raw_account("design"), raw_account("research"), raw_account("alpha"))
    app = ag_app(make_app, state=state)
    alpha = app.antigravity.by_email("alpha@example.com")
    app._ask_ag_switch(alpha)
    base_pump(app, lambda: calls and not app.ag_switching)
    assert calls == [("id-alpha", "app")]
    assert base.toast_text(app).endswith("Antigravity now uses Alpha")
    assert app.rows[alpha.key].view.account.email == "alpha@example.com"


def test_a_second_click_does_not_start_a_second_switch(make_app, monkeypatch):
    calls, release = [], []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.id) or base_pump_wait(release))
    app = ag_app(make_app)
    research = app.antigravity.by_email("research@example.com")
    app._ask_ag_switch(research)
    app._ask_ag_switch(research)
    assert "already in progress" in base.toast_text(app)
    release.append(True)
    base_pump(app, lambda: not app.ag_switching)
    assert calls == ["id-research"]


def test_a_slow_manager_does_not_hold_back_the_claude_list(make_app):
    gate = []

    def slow():
        base_pump_wait(gate)
        return state_of(raw_account("design"))
    app = make_app(load_antigravity=slow)                # make_app returns once the Claude list is in
    assert len(app.shown) == 3 and app.antigravity is None and app.ag_loading
    gate.append(True)
    base_pump(app, lambda: app.antigravity is not None)
    assert [a.name for a in app.ag_shown] == ["Design"]


def test_focus_view_shows_every_antigravity_account_when_none_is_in_use(make_app):
    app = ag_app(make_app, state=state_of(raw_account("research"), raw_account("alpha")), view="focus")
    assert len(app.ag_shown) == 2


def test_no_switch_to_the_account_already_in_use_or_a_blocked_one(make_app, monkeypatch):
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.id))
    blocked = raw_account("research", disabled=True)
    app = ag_app(make_app, state=state_of(raw_account("design"), blocked))
    app._ask_ag_switch(app.antigravity.by_email("design@example.com"))        # the app's account
    assert "already uses" in base.toast_text(app)
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    assert "Disabled" in base.toast_text(app)
    app.root.update()
    assert calls == []


def test_a_switch_goes_to_the_app_unless_only_a_cli_is_signed_in():
    state = state_of(raw_account("design"), raw_account("research"))
    assert app_antigravity.switch_target(state) == "app"
    assert app_antigravity.already_on(state, state.by_email("design@example.com"))       # the app uses it
    assert not app_antigravity.already_on(state, state.by_email("research@example.com"))
    cli = ag._hosts_for(None, "research@example.com", False)
    only_cli = AgState(ag.with_hosts(state.accounts, cli), cli, NOW)
    assert app_antigravity.switch_target(only_cli) == "cli"
    assert app_antigravity.already_on(only_cli, only_cli.by_email("research@example.com"))


def test_a_note_when_the_program_uses_an_account_the_manager_lacks(make_app):
    app = ag_app(make_app, state=state_of(raw_account("research")))
    assert app.ag_message is not None and app.ag_message.winfo_manager() == "grid"
    c = app.ag_message
    texts = " ".join(c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text")
    assert "design@example.com" in texts and "not in FoX's list yet" in texts
    text = summary_text(app)                              # the email in small type under "Antigravity"
    assert "Antigravity design@example.com auto off" in text and "not in FoX's list yet" in text


def test_a_manager_error_is_shown_and_the_claude_list_still_works(make_app):
    app = ag_app(make_app, state=AgState((), (), NOW, "`am list` failed (exit code 1)."))
    assert len(app.shown) == 3 and app.ag_message.winfo_manager() == "grid"


def test_a_crashing_loader_never_stops_the_claude_list(make_app):
    def boom():
        raise RuntimeError("broken")
    app = make_app(load_antigravity=boom)
    base_pump(app, lambda: app.antigravity is not None)
    assert len(app.shown) == 3 and app.antigravity is not None and "broken" in app.antigravity.error


def test_host_wording():
    app_host = Host("app", "Antigravity App", "a@example.com", True, True)
    cli_host = Host("cli", "Antigravity CLI", "a@example.com", False, True)
    assert uses((app_host,)) == "Antigravity App uses"
    assert uses((app_host, cli_host)) == "Antigravity App and CLI use" and hosts_text(()) == ""


def base_pump(app, until, seconds=5.0):
    deadline = time.time() + seconds
    while not until() and time.time() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert until(), "condition never became true"


def base_pump_wait(flag, seconds=5.0):
    """Worker-side wait until the test appends to `flag`."""
    deadline = time.time() + seconds
    while not flag and time.time() < deadline:
        time.sleep(0.01)


# ---------- names and adding accounts ----------

def filter_labels(app):
    c = app.toolbar
    return [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"
            and any(tag.startswith("provider_") for tag in c.gettags(i))]


def test_the_filter_names_where_accounts_are_used(make_app):
    app = ag_app(make_app)
    assert filter_labels(app) == ["All", "VSCode", "Antigravity"]
    card = app.rows[app.ag_shown[0].key]
    texts = " ".join(card.itemcget(i, "text") for i in card.find_all() if card.type(i) == "text")
    assert "GEMINI" in texts and "ANTIGRAVITY" not in texts


def test_an_old_antigravity_filter_setting_becomes_gemini():
    import app_settings as cfg
    assert cfg.from_dict({"provider": "antigravity"}).provider == "gemini"
    assert cfg.from_dict({"provider": "nonsense"}).provider == "all"


def test_add_account_asks_claude_or_gemini(make_app, monkeypatch):
    app = ag_app(make_app)
    started = []
    monkeypatch.setattr(ag, "start_login", lambda: started.append("open antigravity"))
    app._ask_add_account()
    (dialog,) = base.dialogs(app)
    texts = " ".join(dialog.canvas.itemcget(i, "text") for i in dialog.canvas.find_all()
                     if dialog.canvas.type(i) == "text")
    assert "Claude account" in texts and "Gemini account" in texts
    dialog._other(app._ask_add_gemini)                   # the "Gemini account" button
    (gemini,) = base.dialogs(app)
    gemini._other(lambda: app._start_login(ag.start_login))     # "Open Antigravity" is still offered
    assert started == ["open antigravity"]
    base.close_dialogs(app)


def test_sign_in_with_google_adds_the_account_and_says_so(make_app, monkeypatch):
    import gemini_login
    app = ag_app(make_app)
    signed = []
    monkeypatch.setattr(gemini_login, "sign_in",
                        lambda hint=None, dropped=None: signed.append(hint) or "new@example.com")
    app._ask_add_gemini()
    (dialog,) = base.dialogs(app)
    dialog._confirm()                                    # "Sign in with Google"
    base_pump(app, lambda: "Added new@example.com" in base.toast_text(app))
    assert signed == [None] and not app.ag_signing_in    # a new account: Google is given no account to offer


def test_a_failed_google_sign_in_is_reported_and_can_be_tried_again(make_app, monkeypatch):
    import gemini_login

    def refused(hint=None, dropped=None):
        raise gemini_login.GeminiLoginError("The Google sign-in was not finished in time. Try again.")
    monkeypatch.setattr(gemini_login, "sign_in", refused)
    app = ag_app(make_app)
    app._sign_in_gemini()
    base_pump(app, lambda: "not finished in time" in base.toast_text(app))
    assert not app.ag_signing_in


def test_pressing_add_again_starts_the_google_sign_in_over(make_app, monkeypatch):
    import gemini_login
    app = ag_app(make_app)
    waits = []

    def sign_in(hint=None, dropped=None):
        waits.append(dropped)
        if len(waits) == 1:                              # the first page is closed without an answer
            assert dropped.wait(5)
            raise gemini_login.SignInDropped("replaced")
        return "new@example.com"
    monkeypatch.setattr(gemini_login, "sign_in", sign_in)
    app._sign_in_gemini()
    base_pump(app, lambda: len(waits) == 1)
    assert app.ag_signing_in
    app._ask_add_gemini()                                # + again: no "already open", it starts over
    (dialog,) = base.dialogs(app)
    assert "still waiting in your browser is dropped" in dialog_text(dialog)
    dialog._confirm()
    base_pump(app, lambda: "Added new@example.com" in base.toast_text(app) and not app.ag_signing_in)
    assert waits[0].is_set() and not waits[1].is_set()
    for _ in range(30):                                  # the dropped one ends without a word
        app.root.update()
        time.sleep(0.01)
    assert "Added new@example.com" in base.toast_text(app) and not app.errors


def test_a_sign_in_dialog_says_nothing_about_dropping_when_none_is_waiting(make_app):
    app = ag_app(make_app)
    app._ask_add_gemini()
    (dialog,) = base.dialogs(app)
    assert "dropped" not in dialog_text(dialog)
    base.close_dialogs(app)


def test_add_account_goes_straight_to_the_kind_the_filter_shows(make_app, monkeypatch):
    app = ag_app(make_app)
    app._set_provider("gemini")
    app._ask_add_account()
    (dialog,) = base.dialogs(app)
    assert dialog.title() == "Add a Gemini account" or "Gemini" in " ".join(
        dialog.canvas.itemcget(i, "text") for i in dialog.canvas.find_all() if dialog.canvas.type(i) == "text")
    base.close_dialogs(app)


def test_without_the_manager_add_account_is_claude_only(make_app):
    app = make_app()
    app._ask_add_account()
    (dialog,) = base.dialogs(app)
    texts = " ".join(dialog.canvas.itemcget(i, "text") for i in dialog.canvas.find_all()
                     if dialog.canvas.type(i) == "text")
    assert "Add a Claude account" in texts and "Gemini" not in texts
    base.close_dialogs(app)


def test_gemini_sign_in_without_antigravity_says_so(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))          # no Antigravity under this empty folder
    monkeypatch.setattr(ag, "open_antigravity", REAL_OPEN_ANTIGRAVITY)   # conftest's guard, undone here only
    with pytest.raises(AmError, match="not installed"):
        ag.start_login()


class FakeProc:
    returncode = 0

    def poll(self):
        return 0


# ---------- remove, icons, order ----------

def test_delete_forgets_the_account_by_email():
    forgotten = []
    (a,) = ag.parse_accounts(json.dumps([raw_account()]))
    ag.delete(a, forget=forgotten.append)
    assert forgotten == ["design@example.com"]


def menu_labels(app):
    import ui_widgets
    menus = [w for w in app.root.winfo_children() if isinstance(w, ui_widgets.PopupMenu)]
    return [item.text for item in menus[-1].items], menus[-1]


def test_card_menu_has_add_and_remove_and_remove_asks_first(make_app, monkeypatch):
    removed = []
    monkeypatch.setattr(ag, "delete", lambda acct: removed.append(acct.id))
    app = ag_app(make_app)
    research = app.antigravity.by_email("research@example.com")
    app._open_ag_menu(research, 100, 100)
    labels, menu = menu_labels(app)
    assert labels == ["Switch to this account", "Sign in again…", "Add a Gemini account…", "Copy email",
                      "Remove account…"]
    menu.destroy()
    app._ask_remove_gemini(research)
    (dialog,) = base.dialogs(app)
    assert removed == []                                 # nothing is removed before the user confirms
    dialog._confirm()
    base_pump(app, lambda: removed)
    assert removed == ["id-research"]


def test_the_account_in_use_has_no_switch_in_its_menu(make_app):
    app = ag_app(make_app)
    app._open_ag_menu(app.antigravity.by_email("design@example.com"), 100, 100)
    labels, menu = menu_labels(app)
    assert "Switch to this account" not in labels and "Remove account…" in labels
    menu.destroy()


def test_both_accounts_in_use_lead_the_all_list(make_app):
    app = ag_app(make_app, view="all")
    cells = app._cells()
    design = app.antigravity.by_email("design@example.com")
    claude_in_use = app.rows[app.shown[0].number]
    assert app.shown[0].active and cells[0] is claude_in_use and cells[1] is app.rows[design.key]


def test_gemini_plans_have_their_own_colours_and_sparkle():
    import ui_plan
    import ui_theme as theme
    assert ui_plan.plan_glyph("gemini_pro") is None
    assert theme.plan_colors("gemini_pro") != theme.plan_colors("pro")
    assert theme.plan_colors("gemini_ultra") != theme.plan_colors("ultra")
    img = ui_plan.render_sparkle(24, theme.GEMINI_GRADIENTS["gemini_pro"])
    assert img.getpixel((12, 12))[3] == 255 and img.getpixel((1, 1))[3] == 0    # filled centre, clear corner


def test_avatar_marks_render():
    import ui_logos
    mark = ui_logos.render_claude_mark(40)
    assert mark.getpixel((20, 20))[3] == 255 and mark.getpixel((0, 0))[3] == 0


def test_logos_come_from_the_asset_files():
    import ui_logos
    for kind in ("claude", "gemini"):
        assert ui_logos.logo_source(kind) is not None, kind
        img = ui_logos.render_logo(kind, 32)
        assert img.size == (32, 32) and img.getpixel((16, 16))[3] > 0


def test_a_missing_logo_file_falls_back_to_a_drawn_mark(monkeypatch, tmp_path):
    import ui_logos
    monkeypatch.setattr(ui_logos, "resource_path", lambda name: tmp_path / name)
    ui_logos.logo_source.cache_clear()
    try:
        assert ui_logos.logo_source("claude") is None
        for kind in ("claude", "gemini"):
            img = ui_logos.render_logo(kind, 24)
            assert img.size == (24, 24) and img.getpixel((12, 12))[3] == 255
    finally:
        ui_logos.logo_source.cache_clear()


# ---------- best next ----------

def test_best_next_is_the_other_usable_account_with_most_room():
    state = state_of(raw_account("design", five_left=0.9),            # in use: never recommended
                     raw_account("research", five_left=0.3),
                     raw_account("alpha", five_left=0.7),
                     raw_account("blocked", five_left=1.0, disabled=True))
    assert ag.recommend(state, NOW).name == "Alpha"


def test_no_best_next_without_room_or_quota_data():
    full = raw_account("research", five_left=0.0)
    unknown = raw_account("alpha")
    del unknown["quota"]
    assert ag.recommend(state_of(raw_account("design"), full, unknown), NOW) is None


def test_best_next_shows_in_the_summary_and_on_the_card(make_app, monkeypatch):
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.id))
    app = ag_app(make_app, state=state_of(raw_account("design"), raw_account("research", five_left=0.95),
                                          raw_account("alpha", five_left=0.3)))
    text = summary_text(app)
    assert "Next  › alpha@example.com" in text           # research is used by the CLI
    research = app.antigravity.by_email("research@example.com")
    assert research.active                              # the CLI uses it: not recommended
    app_only = (Host("app", "Antigravity App", "design@example.com", True, True),)
    raws = json.dumps([raw_account("design"), raw_account("research", five_left=0.95)])
    app.antigravity = AgState(ag.with_hosts(ag.parse_accounts(raws), app_only), app_only, NOW)
    app._render()
    text = summary_text(app)
    assert "Next  › research@example.com" in text
    research = app.antigravity.by_email("research@example.com")
    card = app.rows[research.key]
    assert card.view.recommended and not app.rows[app.antigravity.in_use().key].view.recommended
    texts = " ".join(card.itemcget(i, "text") for i in card.find_all() if card.type(i) == "text")
    assert "BEST NEXT" in texts
    items = app.summary.find_withtag("agbest")
    x1, y1, x2, y2 = app.summary.bbox(items[-1])
    app._ask_ag_switch(research)                          # what clicking BEST NEXT runs
    base_pump(app, lambda: calls)
    assert calls == ["id-research"] and x2 > x1 and y2 > y1


# ---------- the strip and the tray tooltip ----------

def test_gemini_strip_view_shows_the_account_antigravity_uses():
    import app_surfaces
    view = app_surfaces.gemini_strip_view(state_of(raw_account("design", five_left=0.25),
                                                   raw_account("research")), NOW)
    assert (view.kind, view.name, view.plan, view.note) == ("gemini", "Design", "Pro", "")
    assert [(p.label, p.value, p.status) for p in view.parts][0] == ("5h", "75%", "warn")
    assert view.pct == 75.0
    assert app_surfaces.gemini_tooltip(view) == "\nGemini: Design · 5h 75% · 7d 18%"


def test_gemini_strip_view_says_why_there_are_no_numbers():
    import app_surfaces
    assert app_surfaces.gemini_strip_view(None, NOW) is None
    signed_out = CURRENT.replace("design@example.com", "-                 ").replace("research@exam", "-            ")
    signed_out = signed_out.replace("ple.com", "       ")
    assert app_surfaces.gemini_strip_view(state_of(raw_account("design"), current=signed_out), NOW) is None
    unmanaged = app_surfaces.gemini_strip_view(state_of(raw_account("research")), NOW)
    assert (unmanaged.name, unmanaged.note, unmanaged.pct) == ("design@example.com", "not in FoX's list yet", None)
    blocked = app_surfaces.gemini_strip_view(state_of(raw_account("design", disabled=True)), NOW)
    assert (blocked.note, blocked.parts) == ("blocked", ())
    assert app_surfaces.gemini_tooltip(None) == ""


def test_strip_on_the_taskbar_shows_claude_and_gemini_side_by_side(make_app):
    app = ag_app(make_app)
    app._set_strip("taskbar")
    view = app.strip.view
    assert (view.kind, view.name) == ("claude", "personal")          # Claude first, as before
    assert [(o.kind, o.name, o.where) for o in view.others] == [("gemini", "Design", "Antigravity App · open")]
    c = app.strip.canvas
    texts = [c.itemcget(i, "text").strip() for i in c.find_all() if c.type(i) == "text"]
    assert texts.index("Design") > texts.index("personal")
    assert any(c.type(i) == "line" for i in c.find_all())           # a thin line between the two
    images = [i for i in c.find_all() if c.type(i) == "image"]
    assert len(images) >= 4                                          # a logo and a ring for each account
    assert not app.errors


def test_strip_at_the_top_is_a_slim_row_per_account(make_app):
    app = ag_app(make_app)
    app._set_strip("top")
    strip, s = app.strip, app.ui.s
    from ui_taskbar import ROW_GAP, ROW_H, ROWS_PAD
    assert strip.h == int((2 * ROWS_PAD + 2 * ROW_H + ROW_GAP) * s)       # two rows
    c = strip.canvas
    texts = [c.itemcget(i, "text").strip() for i in c.find_all() if c.type(i) == "text"]
    assert texts.index("VSCode") < texts.index("personal@example.com") < texts.index("Antigravity")   # Claude first
    assert texts.index("Antigravity") < texts.index("PRO") < texts.index("design@example.com")       # plan, email
    assert texts.count("5h") == 2 and texts.count("7d") == 2              # a bar for each limit of each account
    assert not any(c.type(i) == "line" for i in c.find_all())
    assert strip.rect()[2] == strip.area[2] and not app.errors            # still in the very corner


def test_strip_is_claude_only_without_antigravity_manager(make_app):
    app = make_app()
    app._set_strip("top")
    assert app.strip.view.others == () and app.strip.view.kind == "claude"


def test_tray_tooltip_names_the_gemini_account_too(make_app):
    from test_app_surfaces import FakeTray
    app = ag_app(make_app)
    app.tray, app.has_tray = FakeTray(), True
    app._update_tray()
    tooltip = app.tray.states[-1].tooltip
    assert tooltip.startswith("personal") and "\nGemini: Design" in tooltip


# ---------- the "In use now" card ----------

def test_in_use_sides_carry_the_limits_or_say_why_not():
    import in_use
    state = state_of(raw_account("design", five_left=0.25), raw_account("alpha", five_left=0.9))
    side = in_use.gemini_in_use(state, NOW)
    assert (side.kind, side.name, side.where, side.plan.label, side.best) == \
        ("gemini", "design@example.com", "open", "Pro", "alpha@example.com")
    assert [(g.label, g.pct, g.resets) for g in side.gauges] == [("5h", 75.0, "2h 00m"), ("7d", 18.0, "4d 0h")]
    assert in_use.gemini_in_use(None, NOW) is None
    blocked = in_use.gemini_in_use(state_of(raw_account("design", disabled=True)), NOW)
    assert (blocked.note, blocked.gauges) == ("blocked", ())
    unmanaged = in_use.gemini_in_use(state_of(raw_account("research")), NOW)
    assert (unmanaged.name, unmanaged.note) == ("design@example.com", "not in FoX's list yet")
    nobody = in_use.claude_in_use(None, None, NOW, "VSCode")
    assert (nobody.name, nobody.note, nobody.best) == ("No account in use", "switch to an account", None)


def test_the_claude_side_shows_the_fable_limit_as_a_third_ring(make_app):
    import in_use
    from cswap_data import Window
    five = Window("5h", "five_hour", 10.0, NOW + timedelta(hours=2))
    week = Window("7d", "seven_day", 48.0, NOW + timedelta(days=4))
    fable = Window("Fable", "scoped", 30.0, NOW + timedelta(days=3))
    gauges = in_use.gauges_of((five, week, fable), NOW)
    assert [(g.label, g.pct, g.model) for g in gauges] == [("5h", 10.0, False), ("7d", 48.0, False),
                                                          ("Fable", 30.0, True)]
    other = Window("Other", "scoped", 5.0, NOW + timedelta(days=3))
    assert len(in_use.gauges_of((five, week, fable, other), NOW)) == 3        # room for one model ring
    import ui_now
    app = make_app()
    c = tk.Canvas(app.root)
    side = in_use.InUse("claude", "work@example.com", "auto at 95%", None, gauges)
    ui_now.draw_now_card(c, app.ui, 0, 0, 520, (side,))
    texts = [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]
    assert {"5h", "7d", "Fable", "30%"} <= set(texts)


def test_the_card_next_buttons_switch_each_kind(make_app, monkeypatch):
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.id))
    app = ag_app(make_app, state=state_of(raw_account("design"), raw_account("research", five_left=0.95),
                                          raw_account("alpha", five_left=0.3)))
    c = app.summary
    for tag in ("best", "agbest"):                       # Claude's Next, Gemini's Next
        x1, y1, x2, y2 = c.bbox(c.find_withtag(tag)[-1])
        assert x2 > x1 and y2 > y1
    assert "Next  › work@example.com" in summary_text(app) and "Next  › alpha@example.com" in summary_text(app)
    app._ask_ag_switch(app.antigravity.by_email("alpha@example.com"))      # what Gemini's Next runs
    base_pump(app, lambda: calls)
    assert calls == ["id-alpha"] and not app.errors


def test_without_the_manager_the_summary_is_the_claude_row(make_app):
    app = make_app()
    text = summary_text(app)
    assert "ACTIVE NOW" in text and "IN USE NOW" not in text


def test_an_account_google_wants_verified_offers_the_link_in_its_menu(make_app, monkeypatch):
    import app_antigravity
    opened = []
    monkeypatch.setattr(app_antigravity.webbrowser, "open", opened.append)
    raw = raw_account("design")
    raw["quota"] = {**raw["quota"], "is_forbidden": True, "forbidden_reason": "Google wants you to verify this account",
                    "verify_url": "https://accounts.google.com/verify"}
    app = ag_app(make_app, state=state_of(raw))
    acct = app.antigravity.accounts[0]
    assert acct.blocked == "Google wants you to verify this account"
    app._open_ag_menu(acct, 10, 10)
    menu = [w for w in app.root.winfo_children() if w.winfo_class() == "Toplevel"][-1]
    labels = [item.text for item in menu.items]
    assert "Verify in browser" in labels and "Switch to this account" not in labels
    next(item for item in menu.items if item.text == "Verify in browser").command()
    assert opened == ["https://accounts.google.com/verify"]
    menu.destroy()
