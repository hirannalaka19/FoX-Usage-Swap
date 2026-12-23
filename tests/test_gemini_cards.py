"""What the app does with a Gemini account's limits: both limits on the card, the limit
auto-switch watches, accounts that need a new sign-in, and the "Switch now" notification.

No test reaches Google, the real store or Antigravity's login: accounts are injected, a
switch is a recording fake and the browser sign-in is replaced (see also conftest)."""

import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ag_auto  # noqa: E402
import antigravity_data as ag  # noqa: E402
import app_settings as cfg  # noqa: E402
import toasts  # noqa: E402
from test_antigravity import NOW, iso, raw_account, state_of  # noqa: E402
from test_gemini_limits import BASIC, FULL, grouped, parsed, with_logins  # noqa: E402


def cli_state(*raws, cli="design@example.com"):
    """Only the Antigravity CLI is signed in: the one program FoX switches without asking."""
    hosts = ag._hosts_for(None, cli, False)
    return ag.AgState(ag.with_hosts(ag.parse_accounts(json.dumps(list(raws))), hosts), hosts, NOW)


def decide(*raws, watch=ag.WATCH_ANY, level=95.0):
    return ag_auto.decide(cli_state(*raws), NOW, level, None, watch)


def needing_sign_in(name, **quota):
    return with_logins(name, BASIC) | {"quota": raw_account(name, **quota)["quota"]}


def ready(name, **quota):
    return with_logins(name, FULL) | {"quota": raw_account(name, **quota)["quota"]}


# ---------- auto-switch and the limit it watches ----------

def test_only_the_watched_limit_makes_antigravity_move():
    # Design's Gemini limit is nearly used up; its Claude and GPT limit is untouched.
    raws = (grouped("design", gemini=(0.03, 0.9)), grouped("alpha", gemini=(0.9, 0.9)))
    assert decide(*raws).action == "switch"                              # either limit counts
    assert decide(*raws, watch=ag.WATCH_GEMINI).action == "switch"
    assert decide(*raws, watch=ag.WATCH_OTHER).action == "none"


def test_the_account_to_move_to_needs_room_on_the_watched_limit():
    design = grouped("design", gemini=(0.02, 0.9))
    alpha = grouped("alpha", gemini=(0.9, 0.9), other=(0.01, 0.9))        # Gemini room, Claude and GPT full
    beta = grouped("beta", gemini=(0.5, 0.9), other=(0.5, 0.9))
    assert decide(design, alpha, beta, watch=ag.WATCH_GEMINI).target.email == "alpha@example.com"
    assert decide(design, alpha, beta).target.email == "beta@example.com"


def test_the_reason_names_the_limit_when_an_account_has_two():
    d = decide(grouped("design", gemini=(0.03, 0.9)), grouped("alpha"))
    assert d.reason == "design@example.com reached 97% of its 5-hour limit (Gemini Models)"
    d = decide(grouped("design", gemini=(0.5, 0.9), other=(0.5, 0.0)), grouped("alpha"))
    assert d.reason == "design@example.com used up its weekly limit (Claude and GPT models)"
    single = decide(raw_account("design", five_left=0.04), raw_account("alpha", five_left=0.9))
    assert single.reason == "design@example.com reached 96% of its 5-hour limit"


def test_an_account_past_the_level_is_never_chosen_even_with_more_room_overall():
    # Beta is past the level on its 5-hour limit (4% left). Alpha has only 1% of its week left, but can be used.
    d = decide(raw_account("design", five_left=0.02), raw_account("alpha", five_left=0.9, week_left=0.01),
               raw_account("beta", five_left=0.04, week_left=1.0))
    assert d.action == "switch" and d.target.email == "alpha@example.com"


def test_auto_switch_prefers_an_account_that_needs_no_new_sign_in():
    d = decide(raw_account("design", five_left=0.04), needing_sign_in("alpha", five_left=0.9),
               ready("beta", five_left=0.5))
    assert d.action == "switch" and d.target.email == "beta@example.com"
    d = decide(raw_account("design", five_left=0.04), needing_sign_in("alpha", five_left=0.9))
    assert d.target.email == "alpha@example.com"                       # better than staying on a full account


def test_the_same_notice_key_until_the_watched_limit_resets():
    raws = (grouped("design", gemini=(0.02, 0.9)),)
    first, again = decide(*raws, watch=ag.WATCH_GEMINI), decide(*raws, watch=ag.WATCH_GEMINI)
    assert first.action == "stuck" and first.key == again.key and first.key.startswith("design@example.com|ag-auto-stuck|")


def test_the_watched_limit_is_a_validated_setting():
    assert cfg.from_dict({}).ag_auto_limit == "any" and cfg.AG_LIMITS == ag.WATCHES
    assert cfg.from_dict({"ag_auto_limit": "other"}).ag_auto_limit == "other"
    assert cfg.from_dict({"ag_auto_limit": "everything"}).ag_auto_limit == "any"


def test_settings_offer_the_limit_to_watch():
    from ui_settings import SECTIONS
    options = {option.key: option for _name, found in SECTIONS for option in found}
    assert [value for value, _label in options["ag_auto_limit"].choices] == list(ag.WATCHES)


# ---------- links ----------

def test_switch_links_for_gemini_accounts_name_no_account_and_are_strict():
    ref = toasts.reference("Alpha@Example.com ")
    assert ref == toasts.reference("alpha@example.com") and len(ref) == 12 and "alpha" not in ref
    assert toasts.parse_link(f"foxusageswap://agswitch/{ref}?k=abc") == ("agswitch", ref)
    for bad in ("foxusageswap://agswitch", "foxusageswap://agswitch/alpha@example.com",
                f"foxusageswap://agswitch/{ref}/more", f"foxusageswap://agswitch/{ref.upper()}x",
                f"foxusageswap://agswitch/{ref[:-1]}"):
        assert toasts.parse_link(bad) is None, bad
    assert "agswitch" in toasts.GUARDED


def test_the_strip_shows_the_watched_limit():
    import app_surfaces
    state = state_of(grouped("design", gemini=(0.9, 0.6), other=(0.2, 1.0)))
    assert [p.value for p in app_surfaces.gemini_strip_view(state, NOW).parts] == ["80%", "40%"]
    assert [p.value for p in app_surfaces.gemini_strip_view(state, NOW, ag.WATCH_GEMINI).parts] == ["10%", "40%"]


# ---------- the cards ----------

tk = pytest.importorskip("tkinter")

import app_antigravity  # noqa: E402
import app_window  # noqa: E402
import test_antigravity as agt  # noqa: E402
import test_app_window as base  # noqa: E402
from ui_ag_card import SIGN_IN_PROBLEM, AntigravityRow, counts, limit_tip  # noqa: E402

make_app = base.make_app
DESIGN, RESEARCH = "ag:design@example.com", "ag:research@example.com"


def texts_of(canvas):
    return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]


def limits_app(make_app, tmp_path, monkeypatch, *raws, running=False, sign_in_once=False, **settings):
    """The app with these Gemini accounts. Antigravity is signed in with design; a switch is recorded
    in `app.switch_calls`, never carried out."""
    (tmp_path / "settings.json").write_text(json.dumps({"view": "all", "fold_list": False, **settings}),
                                            encoding="utf-8")
    calls = []
    monkeypatch.setattr(ag, "switch", lambda acct, target: calls.append(acct.email) or sign_in_once)
    hosts = ag._hosts_for("design@example.com", None, running)
    accounts = ag.parse_accounts(json.dumps(list(raws)))
    app = agt.ag_app(make_app, state=ag.AgState(ag.with_hosts(accounts, hosts), hosts, NOW))
    app.switch_calls = calls
    return app


def test_a_card_shows_both_limits_with_their_names(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, grouped("design", gemini=(0.9, 0.6), other=(0.2, 1.0)))
    shown = texts_of(app.rows[DESIGN])
    assert "GEMINI MODELS" in shown and "CLAUDE AND GPT MODELS" in shown
    assert [shown.count(label) for label in ("5-hour", "7-day")] == [2, 2]
    assert all(pct in shown for pct in ("10%", "40%", "80%", "0%")) and not app.errors


def test_no_card_has_a_command_box_or_names_the_account_tool(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, grouped("design"), grouped("alpha"))
    assert len(app.rows) > 2                                   # Claude cards and Gemini cards
    for key, card in app.rows.items():
        tags = {tag for item in card.find_all() for tag in card.gettags(item)}
        shown = " ".join(texts_of(card)).lower()
        assert not {"copy", "cmd"} & tags, key
        assert "cswap" not in shown and "claude-swap" not in shown, key
    assert "switch" in {tag for item in app.rows["ag:alpha@example.com"].find_all()
                        for tag in app.rows["ag:alpha@example.com"].gettags(item)}
    assert not app.errors


def test_a_card_with_one_limit_keeps_the_two_big_rings(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"))
    shown = texts_of(app.rows[DESIGN])
    assert "GEMINI MODELS" not in shown and [shown.count(label) for label in ("5-hour", "7-day")] == [1, 1]


def test_a_third_limit_gets_a_row_of_its_own(make_app, tmp_path, monkeypatch):
    raw = grouped("design")
    raw["quota"]["quota_groups"].append({"display_name": "Image models", "buckets": [
        {"bucket_id": "img-5h", "window": "5h", "remaining_fraction": 0.5, "reset_time": iso(timedelta(hours=1))}]})
    two = limits_app(make_app, tmp_path, monkeypatch, grouped("design"))
    height = int(two.rows[DESIGN]["height"])
    two.quit()
    three = limits_app(make_app, tmp_path, monkeypatch, raw)
    assert "IMAGE MODELS" in texts_of(three.rows[DESIGN]) and int(three.rows[DESIGN]["height"]) > height
    assert not three.errors


def test_the_card_says_which_limit_counts():
    account = parsed(grouped(gemini=(0.9, 0.6), other=(0.2, 1.0)))
    gemini, other = account.groups
    assert counts(account, gemini, ag.WATCH_ANY) and counts(account, other, ag.WATCH_ANY)
    assert counts(account, gemini, ag.WATCH_GEMINI) and not counts(account, other, ag.WATCH_GEMINI)
    single = parsed(raw_account())
    assert counts(single, single.groups[0], ag.WATCH_OTHER)              # it has no other limit to go by
    assert "shown only" in limit_tip(other, False, ag.WATCH_GEMINI)
    assert "whichever limit is fuller" in limit_tip(gemini, True, ag.WATCH_ANY)
    assert limit_tip(gemini, True, ag.WATCH_GEMINI) == "Gemini Models: the limit auto-switch and Best next go by"


def test_the_auto_switch_level_is_marked_on_the_account_in_use(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, grouped("design"), grouped("research"),
                     ag_auto_switch=True, ag_auto_switch_pct=90, ag_auto_limit="gemini")
    assert app.rows[DESIGN].view.auto_pct == 90 and app.rows[RESEARCH].view.auto_pct is None
    assert {app.rows[key].view.watch for key in (DESIGN, RESEARCH)} == {"gemini"}
    app.apply_setting("ag_auto_switch", False)
    assert app.rows[DESIGN].view.auto_pct is None and app.switch_calls == []


def test_best_next_and_the_gadget_follow_the_watched_limit(make_app, tmp_path, monkeypatch):
    # Alpha has Gemini room but no Claude and GPT room; Beta the other way round.
    app = limits_app(make_app, tmp_path, monkeypatch, grouped("design", gemini=(0.9, 0.6), other=(0.2, 1.0)),
                     grouped("alpha", gemini=(0.9, 0.9), other=(0.05, 0.9)),
                     grouped("beta", gemini=(0.3, 0.9), other=(0.95, 0.9)))
    best = lambda: [key for key in app.rows if str(key).startswith("ag:") and app.rows[key].view.recommended]  # noqa: E731
    assert best() == ["ag:beta@example.com"] and "80%" in agt.summary_text(app)
    app.apply_setting("ag_auto_limit", "gemini")
    assert best() == ["ag:alpha@example.com"] and "10%" in agt.summary_text(app) and "80%" not in agt.summary_text(app)


def test_changing_the_watched_limit_acts_at_once(make_app, tmp_path, monkeypatch):
    # Design's Gemini limit is used up, its Claude and GPT limit is not.
    app = limits_app(make_app, tmp_path, monkeypatch, grouped("design", gemini=(0.02, 0.9)), grouped("alpha"),
                     ag_auto_switch=True, ag_auto_limit="other")
    assert app.switch_calls == []
    app.apply_setting("ag_auto_limit", "gemini")
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    assert app.switch_calls == ["alpha@example.com"]


def test_gemini_auto_switch_keeps_the_numbers_fresh_from_the_tray(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"))
    monkeypatch.setattr(app, "_window_visible", lambda: False)
    monkeypatch.setattr(app, "_surface_open", lambda: False)
    assert app._refresh_interval() == app_window.REFRESH_HIDDEN_MS
    app.settings = app.settings.with_changes(ag_auto_switch=True)
    assert app._refresh_interval() == app_window.REFRESH_VISIBLE_MS


def test_compact_rows_show_the_watched_limit_and_the_sign_in_mark(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, grouped("design", gemini=(0.9, 0.6), other=(0.2, 1.0)),
                     with_logins("research", BASIC), compact=True, ag_auto_limit="gemini")
    row, needy = app.rows[DESIGN], app.rows[RESEARCH]
    assert isinstance(row, AntigravityRow) and "10%" in texts_of(row) and "80%" not in texts_of(row)
    assert needy.find_withtag("problem") and needy.find_withtag("switch") and not row.find_withtag("problem")


def test_the_model_list_shows_only_the_numbers_google_reported(make_app, tmp_path, monkeypatch):
    models = [{"name": "a", "display_name": "With number", "percentage": 62.0, "reset_time": iso(timedelta(hours=3))},
              {"name": "b", "display_name": "No number", "percentage": None, "reset_time": ""}]
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design", models=models))
    app._toggle_ag_details(app.antigravity.by_email("design@example.com"))
    shown = texts_of(app.rows[DESIGN])
    assert "With number" in shown and "No number" in shown
    (left,) = [text for text in shown if "% left" in text]
    assert left.startswith("62% left · resets in ") and not app.errors


# ---------- accounts that need a new sign-in ----------

def test_an_account_that_needs_a_sign_in_says_so_on_its_card(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), with_logins("research", BASIC))
    card = app.rows[RESEARCH]
    assert card.view.problem is SIGN_IN_PROBLEM and "Needs a new sign-in" in texts_of(card)
    assert card.find_withtag("relogin") and card.find_withtag("switch")     # "Sign in", and it can still switch
    assert app.rows[DESIGN].view.problem is None and not app.rows[DESIGN].find_withtag("relogin")


def test_the_account_in_use_is_not_asked_to_sign_in(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, with_logins("design", BASIC), raw_account("research"))
    assert app.antigravity.by_email("design@example.com").needs_sign_in
    assert app.rows[DESIGN].view.problem is None


def test_sign_in_on_the_card_renews_that_accounts_login(make_app, tmp_path, monkeypatch):
    import gemini_login
    hints = []
    monkeypatch.setattr(gemini_login, "sign_in",
                        lambda hint=None, dropped=None: hints.append(hint) or "research@example.com")
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), with_logins("research", BASIC))
    app._ag_actions().relogin(app.antigravity.by_email("research@example.com"))       # the card's "Sign in"
    (dialog,) = base.dialogs(app)
    assert "research@example.com" in agt.dialog_text(dialog) and "Nothing is switched" in agt.dialog_text(dialog)
    dialog._confirm()
    agt.base_pump(app, lambda: "Signed in to research@example.com again" in base.toast_text(app))
    assert hints == ["research@example.com"] and app.switch_calls == [] and not app.ag_signing_in


def test_a_sign_in_with_another_account_says_which_one_it_was(make_app, tmp_path, monkeypatch):
    import gemini_login
    monkeypatch.setattr(gemini_login, "sign_in", lambda hint=None, dropped=None: "other@example.com")
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), with_logins("research", BASIC))
    app._sign_in_gemini("research@example.com")
    agt.base_pump(app, lambda: "still needs its own sign-in" in base.toast_text(app))
    assert "That was other@example.com. Research still needs its own sign-in" in base.toast_text(app)


def test_the_card_menu_offers_to_sign_in_again(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), raw_account("research"))
    app._open_ag_menu(app.antigravity.by_email("design@example.com"), 100, 100)
    labels, menu = agt.menu_labels(app)
    assert "Sign in again…" in labels and "Switch to this account" not in labels      # also for the one in use
    menu.destroy()


def test_a_switch_to_an_account_that_needs_a_sign_in_asks_first(make_app, tmp_path, monkeypatch):
    import gemini_login
    hints = []
    monkeypatch.setattr(gemini_login, "sign_in", lambda hint=None, dropped=None: hints.append(hint) or hint)
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), with_logins("research", BASIC))
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    (dialog,) = base.dialogs(app)
    assert "needs a new sign-in" in agt.dialog_text(dialog) and app.switch_calls == []
    dialog._confirm()                                                   # "Sign in first"
    agt.base_pump(app, lambda: hints == ["research@example.com"] and not app.ag_signing_in)
    assert app.switch_calls == []                                       # signing in switches nothing


def test_switch_anyway_goes_ahead_and_says_what_antigravity_may_do(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), with_logins("research", BASIC),
                     sign_in_once=True)
    asked = []
    monkeypatch.setattr(app, "_dialog", lambda **kwargs: asked.append(kwargs))
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    label, switch_anyway = asked[0]["other"]
    assert label == "Switch anyway" and asked[0]["confirm"] == "Sign in first" and app.switch_calls == []
    switch_anyway()
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    assert app.switch_calls == ["research@example.com"] and len(asked) == 1
    assert "may ask Research to sign in once" in base.toast_text(app)


def test_an_account_with_a_complete_login_switches_without_a_question(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), with_logins("research", BASIC, FULL))
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    assert app.switch_calls == ["research@example.com"] and base.dialogs(app) == []


def test_an_auto_switch_says_when_antigravity_may_ask_for_a_sign_in(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design", five_left=0.04),
                     raw_account("alpha", five_left=0.9), sign_in_once=True, ag_auto_switch=True)
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    text = base.toast_text(app)
    assert "Antigravity now uses alpha@example.com" in text and "may ask it to sign in once" in text


# ---------- "Switch now" on the auto-switch notification ----------

def manual_app(make_app, tmp_path, monkeypatch, live=True):
    """Antigravity is open on design, which is full; alpha has room. Auto-switch has just said so."""
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design", five_left=0.04),
                     raw_account("alpha", five_left=0.9), running=True)
    monkeypatch.setattr(app_antigravity.antigravity_live, "follows_login", lambda: live)
    notes = []
    monkeypatch.setattr(app, "_notify_once", lambda key, text, buttons=(): notes.append((text, buttons)))
    app.settings = app.settings.with_changes(ag_auto_switch=True)
    app._run_ag_auto()
    return app, notes


def test_the_auto_switch_notification_offers_switch_now(make_app, tmp_path, monkeypatch):
    app, notes = manual_app(make_app, tmp_path, monkeypatch)
    ((text, buttons),) = notes
    assert text.splitlines() == ["Antigravity: design@example.com reached 96% of its 5-hour limit.",
                                 "alpha@example.com has room. Switch now?"]
    assert [button.label for button in buttons] == ["Switch now", "Open"] and app.switch_calls == []
    link = buttons[0].link
    assert "alpha" not in link and "example.com" not in link            # the link names no account
    assert toasts.parse_link(link) == ("agswitch", toasts.reference("alpha@example.com"))
    assert toasts.trusted(link, app.link_key)
    app.handle_request(link)                                           # what Windows sends when it is pressed
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    assert app.switch_calls == ["alpha@example.com"] and base.dialogs(app) == [] and not app.errors


def test_the_notification_says_when_antigravity_has_to_be_closed(make_app, tmp_path, monkeypatch):
    _app, notes = manual_app(make_app, tmp_path, monkeypatch, live=False)
    assert notes[0][0].endswith("Switch now? FoX asks you to close Antigravity first.")


def test_the_note_names_a_target_that_needs_a_sign_in():
    decision = ag_auto.AgDecision("manual", parsed(with_logins("alpha", BASIC)),
                                  "design@example.com reached 96% of its 5-hour limit")
    assert app_antigravity.manual_note(decision, True).splitlines()[1] == \
        "alpha@example.com has room. Switch now? Alpha needs a new sign-in first."


def test_a_switch_link_from_elsewhere_is_asked_about_first(make_app, tmp_path, monkeypatch):
    app, _notes = manual_app(make_app, tmp_path, monkeypatch)
    for forged in (toasts.link("agswitch", toasts.reference("alpha@example.com")),
                   toasts.link("agswitch", toasts.reference("alpha@example.com"), key="guess")):
        base.close_dialogs(app)
        app.root.withdraw()
        app.handle_request(forged)                                      # what a web page could open
        (dialog,) = base.dialogs(app)
        assert "Switch Antigravity to Alpha?" in agt.dialog_text(dialog) and app.switch_calls == []
        assert app._window_visible()
    dialog._confirm()
    agt.base_pump(app, lambda: app.switch_calls and not app.ag_switching)
    assert app.switch_calls == ["alpha@example.com"]


def test_a_switch_link_for_an_account_that_is_gone_only_says_so(make_app, tmp_path, monkeypatch):
    app, _notes = manual_app(make_app, tmp_path, monkeypatch)
    app.handle_request(toasts.link("agswitch", toasts.reference("gone@example.com"), key=app.link_key))
    assert "not here any more" in base.toast_text(app) and app.switch_calls == [] and base.dialogs(app) == []
    app.antigravity = None                                              # the accounts have not been read yet
    app.handle_request(toasts.link("agswitch", toasts.reference("alpha@example.com"), key=app.link_key))
    assert "still loading" in base.toast_text(app) and app.switch_calls == []
