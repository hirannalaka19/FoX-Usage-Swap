"""Gemini limits as Google reports them: a number per model, both groups of limits per
account, which logins need a new sign-in, and how often Google is asked.

Nothing here reaches Google or the real store: posters, clocks and the store are faked
(conftest also closes the real token endpoint for every test)."""

import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import antigravity_data as ag  # noqa: E402
import gemini_api  # noqa: E402
import gemini_check  # noqa: E402
import gemini_store  # noqa: E402
import in_use  # noqa: E402
import view  # noqa: E402
from gemini_api import Renewed  # noqa: E402
from test_antigravity import NOW, account_record, iso, make_loader, raw_account, state_of  # noqa: E402
from test_gemini_backend import fake_poster, recording_poster  # noqa: E402

BASIC = "openid https://www.googleapis.com/auth/cloud-platform"
FULL = f"{BASIC} {gemini_api.AICODE_SCOPE}"
RESET = "2030-01-01T00:00:00Z"


def bucket(prefix, window, left, reset=None):
    return {"bucket_id": f"{prefix}-{window}", "window": window, "remaining_fraction": left,
            "reset_time": reset or iso(timedelta(hours=2) if window == "5h" else timedelta(days=4))}


def two_groups(gemini=(0.66, 0.82), other=(1.0, 1.0)):
    """The two limits Google keeps per account, as (5-hour left, weekly left) each."""
    return [
        {"display_name": "Gemini Models", "buckets": [bucket("gemini", "weekly", gemini[1]),
                                                      bucket("gemini", "5h", gemini[0])]},
        {"display_name": "Claude and GPT models", "buckets": [bucket("3p", "weekly", other[1]),
                                                              bucket("3p", "5h", other[0])]},
    ]


def grouped(name="design", gemini=(0.66, 0.82), other=(1.0, 1.0), **extra):
    raw = raw_account(name, **extra)
    raw["quota"]["quota_groups"] = two_groups(gemini, other)
    return raw


def parsed(raw):
    (account,) = ag.parse_accounts(json.dumps([raw]))
    return account


# ---------- a number per model ----------

def models_from(models):
    poster = fake_poster({"loadCodeAssist": (200, {}), "retrieveUserQuotaSummary": (200, {"groups": []}),
                          "fetchAvailableModels": (200, {"models": models})})
    return {m["name"]: m for m in gemini_api.fetch_quota("access", poster)["models"]}


def test_each_model_gets_the_number_google_reports():
    found = models_from({
        "gemini-high": {"displayName": "Gemini (High)", "quotaInfo": {"remainingFraction": 0.62, "resetTime": RESET}},
        "gemini-full": {"displayName": "Gemini (Full)", "quotaInfo": {"remainingFraction": 1}},
    })
    assert (found["gemini-high"]["percentage"], found["gemini-high"]["reset_time"]) == (62.0, RESET)
    assert (found["gemini-full"]["percentage"], found["gemini-full"]["reset_time"]) == (100.0, "")


def test_a_reported_limit_without_a_number_is_used_up():
    # As in Antigravity's own window: Google leaves the number out once nothing is left.
    found = models_from({"claude": {"displayName": "Claude", "quotaInfo": {"resetTime": RESET}}})
    assert (found["claude"]["percentage"], found["claude"]["reset_time"]) == (0.0, RESET)


def test_a_model_without_a_limit_of_its_own_gets_no_number():
    found = models_from({"plain": {"displayName": "Plain"}, "empty": {"displayName": "Empty", "quotaInfo": {}},
                         "odd": {"displayName": "Odd", "quotaInfo": {"remainingFraction": "a lot"}}})
    assert [found[name]["percentage"] for name in ("plain", "empty", "odd")] == [None, None, None]


def test_a_model_number_stays_between_0_and_100():
    found = models_from({"over": {"displayName": "Over", "quotaInfo": {"remainingFraction": 1.4}},
                         "under": {"displayName": "Under", "quotaInfo": {"remainingFraction": -0.2, "resetTime": RESET}}})
    assert (found["over"]["percentage"], found["under"]["percentage"]) == (100.0, 0.0)


def test_the_card_shows_no_number_for_a_model_without_one():
    account = parsed(raw_account(models=[
        {"name": "a", "display_name": "With number", "percentage": 62.0, "reset_time": iso(timedelta(hours=3))},
        {"name": "b", "display_name": "No number", "percentage": None, "reset_time": ""},
    ]))
    by_name = {m.name: m for m in account.models}
    assert by_name["With number"].pct_left == 62.0 and by_name["No number"].pct_left is None
    from ui_ag_card import model_line
    assert model_line(by_name["With number"], NOW) == "62% left · resets in 3h 00m"
    assert model_line(by_name["No number"], NOW) == ""


def test_a_model_limit_whose_reset_time_passed_is_full_again():
    from ui_ag_card import model_line
    model = ag.Model("Gemini", 4.0, NOW - timedelta(minutes=1), True)
    assert ag.model_left(model, NOW) == 100.0 and model_line(model, NOW) == "100% left"
    assert ag.model_left(ag.Model("Gemini", None, None, True), NOW) is None


def test_variants_of_one_model_prefer_a_known_number():
    account = parsed(raw_account(models=[
        {"name": "m-a", "display_name": "Gemini", "percentage": None, "reset_time": ""},
        {"name": "m-b", "display_name": "Gemini", "percentage": 70, "reset_time": ""},
        {"name": "m-c", "display_name": "Gemini", "percentage": 40, "reset_time": ""},
    ]))
    assert [(m.name, m.pct_left) for m in account.models] == [("Gemini", 40.0)]


# ---------- what Google answers ----------

def test_the_accounts_project_is_kept_with_its_limits():
    poster = fake_poster({"loadCodeAssist": (200, {"cloudaicompanionProject": "proj-1"}),
                          "retrieveUserQuotaSummary": (200, {"groups": []}),
                          "fetchAvailableModels": (200, {"models": {}})})
    assert gemini_api.fetch_quota("access", poster)["project"] == "proj-1"


def test_a_login_google_no_longer_takes_is_told_apart():
    poster = fake_poster({"loadCodeAssist": (401, {}), "retrieveUserQuotaSummary": (401, {}),
                          "fetchAvailableModels": (401, {})})
    with pytest.raises(gemini_api.LoginRejected):
        gemini_api.fetch_quota("access", poster)
    assert issubclass(gemini_api.LoginRejected, gemini_api.GeminiApiError)


def test_an_odd_answer_for_the_limits_is_an_error_not_empty_limits():
    # An answer without limits used to be saved as "no limits", which emptied the card.
    poster = fake_poster({"loadCodeAssist": (200, {}), "retrieveUserQuotaSummary": (400, {"error": {}}),
                          "fetchAvailableModels": (200, {"models": {}})})
    with pytest.raises(gemini_api.GeminiApiError, match="HTTP 400"):
        gemini_api.fetch_quota("access", poster)


def test_an_odd_answer_for_the_models_leaves_the_model_list_out():
    poster = fake_poster({"loadCodeAssist": (200, {}), "retrieveUserQuotaSummary": (200, {"groups": []}),
                          "fetchAvailableModels": (404, {"error": {}})})
    assert "models" not in gemini_api.fetch_quota("access", poster)


def test_the_quick_check_asks_only_for_the_limits():
    sent = []
    summary = {"groups": [{"displayName": "Gemini Models", "buckets": [
        {"bucketId": "gemini-5h", "window": "5h", "remainingFraction": 0.4, "resetTime": RESET}]}]}
    poster = recording_poster({"retrieveUserQuotaSummary": (200, summary)}, sent)
    groups = gemini_api.fetch_groups("access", "proj-1", poster)
    assert sent == [("retrieveUserQuotaSummary", {"project": "proj-1"})]
    assert groups[0]["buckets"][0]["remaining_fraction"] == 0.4


@pytest.mark.parametrize("status, error", [(401, gemini_api.LoginRejected), (403, gemini_api.GeminiApiError),
                                           (400, gemini_api.GeminiApiError)])
def test_a_quick_check_google_refuses_is_an_error(status, error):
    with pytest.raises(error):
        gemini_api.fetch_groups("access", "proj-1", fake_poster({"retrieveUserQuotaSummary": (status, {})}))


# ---------- both limits of an account ----------

def test_each_of_an_accounts_limits_is_kept_with_its_name():
    account = parsed(grouped(gemini=(0.9, 0.6), other=(0.2, 1.0)))
    assert [(g.name, g.kind) for g in account.groups] == [("Gemini Models", "gemini"),
                                                          ("Claude and GPT models", "other")]
    assert [[(w.kind, w.pct) for w in g.windows] for g in account.groups] == [
        [("five_hour", 10.0), ("seven_day", 40.0)], [("five_hour", 80.0), ("seven_day", 0.0)]]


def test_the_fullest_of_each_still_counts_when_any_limit_is_watched():
    account = parsed(grouped(gemini=(0.9, 0.6), other=(0.2, 1.0)))
    assert [(w.kind, w.pct) for w in account.windows] == [("five_hour", 80.0), ("seven_day", 40.0)]
    assert ag.watched_windows(account) == account.windows == ag.watched_windows(account, ag.WATCH_ANY)


def test_one_limit_can_be_watched_on_its_own():
    account = parsed(grouped(gemini=(0.9, 0.6), other=(0.2, 1.0)))
    assert [(w.kind, w.pct) for w in ag.watched_windows(account, ag.WATCH_GEMINI)] == [
        ("five_hour", 10.0), ("seven_day", 40.0)]
    assert [(w.kind, w.pct) for w in ag.watched_windows(account, ag.WATCH_OTHER)] == [
        ("five_hour", 80.0), ("seven_day", 0.0)]


def test_an_account_without_the_watched_limit_is_judged_on_what_it_has():
    account = parsed(raw_account(five_left=0.5))                 # one limit only: "Gemini Models"
    assert ag.watched_windows(account, ag.WATCH_OTHER) == account.windows
    assert len(account.groups) == 1 and account.groups[0].kind == "gemini"


def test_limits_without_usable_numbers_are_left_out():
    raw = raw_account()
    raw["quota"]["quota_groups"] = [{"display_name": "Empty", "buckets": []}, "nonsense",
                                    {"display_name": None, "buckets": [bucket("x", "5h", 0.5)]}]
    account = parsed(raw)
    assert [(g.name, g.kind) for g in account.groups] == [("Limit 3", "other")]


def test_room_left_and_best_next_follow_the_watched_limit():
    # Design is in use. Alpha has Gemini room but no Claude/GPT room; Beta the other way round.
    state = state_of(grouped("design", gemini=(0.1, 0.5)),
                     grouped("alpha", gemini=(0.9, 0.9), other=(0.05, 0.9)),
                     grouped("beta", gemini=(0.3, 0.9), other=(0.95, 0.9)))
    alpha, beta = state.by_email("alpha@example.com"), state.by_email("beta@example.com")
    assert ag.room_left(alpha, NOW) == pytest.approx(5.0) and ag.room_left(alpha, NOW, ag.WATCH_GEMINI) == pytest.approx(90.0)
    assert ag.recommend(state, NOW) is beta                          # fullest of each: 30% left beats 5%
    assert ag.recommend(state, NOW, ag.WATCH_GEMINI) is alpha
    assert ag.recommend(state, NOW, ag.WATCH_OTHER) is beta


def test_the_gadget_shows_the_watched_limit():
    state = state_of(grouped("design", gemini=(0.9, 0.6), other=(0.2, 1.0)))
    assert [(g.label, g.pct) for g in in_use.gemini_in_use(state, NOW).gauges] == [("5h", 80.0), ("7d", 40.0)]
    watched = in_use.gemini_in_use(state, NOW, watch=ag.WATCH_GEMINI)
    assert [(g.label, g.pct) for g in watched.gauges] == [("5h", 10.0), ("7d", 40.0)]


def test_sorting_by_room_follows_the_watched_limit():
    accounts = [parsed(grouped("alpha", gemini=(0.9, 0.9), other=(0.05, 0.9))),
                parsed(grouped("beta", gemini=(0.3, 0.9), other=(0.95, 0.9)))]
    assert [a.name for a in view.sort_ag(accounts, "room", NOW)] == ["Beta", "Alpha"]
    assert [a.name for a in view.sort_ag(accounts, "room", NOW, ag.WATCH_GEMINI)] == ["Alpha", "Beta"]


# ---------- logins that need a new sign-in ----------

def with_logins(name, *scopes):
    """An account whose logins were renewed with these permissions ("" = not asked yet)."""
    raw = account_record(name)
    logins = [{"refresh_token": f"refresh-{name}-{i}", **({"scope": scope} if scope else {})}
              for i, scope in enumerate(scopes)]
    raw["token"], raw["other_logins"] = logins[0], logins[1:]
    return raw


def test_an_account_needs_a_new_sign_in_when_no_login_has_the_new_permission():
    assert parsed(with_logins("design", BASIC)).needs_sign_in
    assert parsed(with_logins("design", BASIC, BASIC)).needs_sign_in
    assert not parsed(with_logins("design", BASIC, FULL)).needs_sign_in       # one complete login is enough
    assert not parsed(with_logins("design", FULL)).needs_sign_in


def test_nothing_is_claimed_while_the_permissions_are_not_known():
    assert not parsed(with_logins("design", "")).needs_sign_in
    assert not parsed(raw_account("design")).needs_sign_in
    assert parsed(with_logins("design", "", BASIC)).needs_sign_in             # what is known says no


def test_the_permissions_are_read_but_no_login_is_kept():
    account = parsed(with_logins("design", BASIC))
    assert "refresh-design" not in repr(account) and BASIC not in repr(account)


def test_best_next_prefers_an_account_that_can_switch_without_a_new_sign_in():
    incomplete = with_logins("alpha", BASIC) | {"quota": raw_account("alpha", five_left=0.9)["quota"]}
    complete = with_logins("beta", FULL) | {"quota": raw_account("beta", five_left=0.5)["quota"]}
    state = state_of(raw_account("design", five_left=0.1), incomplete, complete)
    assert ag.recommend(state, NOW).email == "beta@example.com"


def test_an_account_that_needs_a_sign_in_is_still_offered_when_no_other_has_room():
    incomplete = with_logins("alpha", BASIC) | {"quota": raw_account("alpha", five_left=0.9)["quota"]}
    nearly_full = with_logins("beta", FULL) | {"quota": raw_account("beta", five_left=0.02)["quota"]}
    state = state_of(raw_account("design", five_left=0.1), incomplete, nearly_full)
    assert ag.recommend(state, NOW).email == "alpha@example.com"


# ---------- the store keeps what a login may do ----------

def stored_logins(email):
    record = gemini_store.record_for(email)
    return [record["token"], *record.get("other_logins", [])]


def test_a_logins_permissions_are_noted_with_that_login():
    gemini_store.add_login("a@example.com", {"refresh_token": "old"}, {})
    gemini_store.add_login("a@example.com", {"refresh_token": "new"}, {})
    gemini_store.note_scope("a@example.com", "old", BASIC)
    gemini_store.note_scope("a@example.com", "new", FULL)
    assert {t["refresh_token"]: t.get("scope") for t in stored_logins("a@example.com")} == {"new": FULL, "old": BASIC}
    gemini_store.note_scope("a@example.com", "unknown-login", FULL)          # no such login: nothing changes
    gemini_store.note_scope("nobody@example.com", "new", FULL)               # no such account: nothing written
    assert gemini_store.record_for("nobody@example.com") is None


def test_the_permissions_stay_with_their_login_when_another_becomes_the_stored_one():
    gemini_store.add_login("a@example.com", {"refresh_token": "old", "scope": BASIC, "project_id": "p-1"}, {})
    gemini_store.remember_login("a@example.com", {"refresh_token": "other"})
    gemini_store.adopt_token("a@example.com", {"refresh_token": "other"})
    record = gemini_store.record_for("a@example.com")
    assert record["token"]["refresh_token"] == "other" and "scope" not in record["token"]   # not the old one's
    assert record["token"]["project_id"] == "p-1"                                           # other details stay
    assert record["other_logins"] == [{"refresh_token": "old", "scope": BASIC}]


def test_a_new_sign_in_keeps_the_older_login_with_its_permissions():
    gemini_store.add_login("a@example.com", {"refresh_token": "old", "scope": BASIC}, {})
    gemini_store.add_login("a@example.com", {"refresh_token": "new", "scope": FULL}, {})
    record = gemini_store.record_for("a@example.com")
    assert record["token"] == {"refresh_token": "new", "scope": FULL}
    assert record["other_logins"] == [{"refresh_token": "old", "scope": BASIC}]


# ---------- asking Google: tokens are reused, permissions are learned ----------

class FakeGoogle:
    """Counts renewals and answers each login with its permissions; `dead` logins are refused."""

    def __init__(self, scopes, dead=(), expires_in=3600):
        self.scopes, self.dead, self.expires_in = scopes, set(dead), expires_in
        self.renewals, self.notes, self.fetched = [], [], []

    def renew(self, refresh_token):
        self.renewals.append(refresh_token)
        if refresh_token in self.dead:
            raise gemini_api.GeminiApiError("Google would not refresh this account's login (invalid_grant)")
        return Renewed(f"access-{refresh_token}-{len(self.renewals)}", self.expires_in, self.scopes.get(refresh_token, ""))

    def checker(self, clock, **extra):
        def fetch(access, project=None):
            self.fetched.append(("full", access, project))
            return {"subscription_tier": "pro", "quota_groups": [], "models": [], "project": project or "proj-new"}

        def fetch_groups(access, project):
            self.fetched.append(("quick", access, project))
            return [{"display_name": "Gemini Models", "buckets": []}]
        defaults = dict(renew=self.renew, candidates=gemini_store.login_candidates,
                        adopt=lambda email, token: None,
                        note=lambda email, refresh, scope: self.notes.append((email, refresh, scope)),
                        fetch=fetch, fetch_groups=fetch_groups, clock=clock)
        return gemini_check.QuotaChecker(**{**defaults, **extra})


def one_login(name="design", **quota):
    return {"email": f"{name}@example.com", "token": {"refresh_token": "r1"}, "quota": quota}


def test_an_access_token_is_reused_until_shortly_before_it_runs_out():
    google, clock = FakeGoogle({"r1": FULL}), [0.0]
    checker = google.checker(lambda: clock[0])
    record = one_login()
    checker.full(record)
    clock[0] += 600
    checker.full(record)
    assert google.renewals == ["r1"]                                   # the second check asked for no new token
    assert [access for _kind, access, _p in google.fetched] == ["access-r1-1", "access-r1-1"]
    clock[0] += 3600 - 600 - gemini_api.TOKEN_SKEW_S + 1               # five minutes before it runs out
    checker.full(record)
    assert google.renewals == ["r1", "r1"] and google.fetched[-1][1] == "access-r1-2"


def test_a_token_google_stops_taking_is_dropped_and_asked_for_again():
    google, clock, answers = FakeGoogle({"r1": FULL}), [0.0], []

    def fetch(access, project=None):
        answers.append(access)
        if access == "access-r1-1" and len(answers) == 2:
            raise gemini_api.LoginRejected("Google did not accept this login.")
        return {"quota_groups": [], "models": []}
    checker = google.checker(lambda: clock[0], fetch=fetch)
    checker.full(one_login())
    checker.full(one_login())                                          # the kept token is refused once
    assert answers == ["access-r1-1", "access-r1-1", "access-r1-2"] and google.renewals == ["r1", "r1"]


def test_what_a_login_may_do_is_noted_the_first_time_google_says_so():
    google = FakeGoogle({"r1": BASIC})
    record = one_login()
    google.checker(lambda: 0.0).full(record)
    assert google.notes == [("design@example.com", "r1", BASIC)]
    assert record["token"]["scope"] == BASIC                           # and seen at once, not a check later


def test_every_login_of_an_account_is_asked_once_what_it_may_do():
    google, clock = FakeGoogle({"r1": BASIC, "r2": FULL, "r3": BASIC}, dead={"r3"}), [0.0]
    checker = google.checker(lambda: clock[0])
    record = {"email": "design@example.com", "token": {"refresh_token": "r1"},
              "other_logins": [{"refresh_token": "r2"}, {"refresh_token": "r3"}], "quota": {}}
    checker.full(record)
    assert google.renewals == ["r1", "r2", "r3"]
    assert sorted(google.notes) == [("design@example.com", "r1", BASIC), ("design@example.com", "r2", FULL)]
    clock[0] += 300
    checker.full(record)
    assert google.renewals == ["r1", "r2", "r3"]                       # not again: known, or refused in this run
    assert parsed({**account_record("design"), "token": record["token"],
                   "other_logins": record["other_logins"]}).needs_sign_in is False


def test_a_login_whose_permissions_are_known_is_not_asked_again_after_a_restart():
    google = FakeGoogle({"r1": BASIC, "r2": FULL})
    record = {"email": "design@example.com", "token": {"refresh_token": "r1", "scope": BASIC},
              "other_logins": [{"refresh_token": "r2", "scope": FULL}], "quota": {}}
    google.checker(lambda: 0.0).full(record)
    assert google.renewals == ["r1"] and google.notes == []            # only the one the check itself needs


def test_the_quick_check_needs_the_accounts_project():
    google = FakeGoogle({"r1": FULL})
    checker = google.checker(lambda: 0.0)
    assert checker.limits(one_login()) is None and google.renewals == []     # no project yet: Google would say 0%
    assert checker.limits(one_login(project="proj-1")) == [{"display_name": "Gemini Models", "buckets": []}]
    assert google.fetched == [("quick", "access-r1-1", "proj-1")]


def test_the_quick_check_takes_the_project_stored_with_the_login_too():
    google = FakeGoogle({"r1": FULL})
    record = {"email": "design@example.com", "token": {"refresh_token": "r1", "project_id": "proj-login"}, "quota": {}}
    google.checker(lambda: 0.0).limits(record)
    assert google.fetched == [("quick", "access-r1-1", "proj-login")]


def test_a_check_falls_back_to_a_login_google_still_renews():
    google, adopted = FakeGoogle({"r2": FULL}, dead={"r1"}), []
    checker = google.checker(lambda: 0.0, adopt=lambda email, token: adopted.append(token["refresh_token"]))
    record = {"email": "design@example.com", "token": {"refresh_token": "r1"},
              "other_logins": [{"refresh_token": "r2"}], "quota": {}}
    assert checker.full(record)["subscription_tier"] == "pro" and adopted == ["r2"]


def test_an_account_without_a_login_is_not_checked():
    google = FakeGoogle({})
    assert google.checker(lambda: 0.0).full({"email": "design@example.com", "quota": {}}) is None


# ---------- how often: the account in use every minute ----------

def quick_loader(records, clock, quick, saved=None, calls=None, **extra):
    loader = make_loader(records, calls=calls, clock=clock, **extra)
    loader.refresh_limits = quick
    if saved is not None:
        loader.save_quota = lambda email, quota: saved.append((email, quota))
    return loader


def test_the_account_in_use_is_checked_every_minute_and_the_others_every_five():
    clock, full, quick = [1000.0], [], []
    loader = quick_loader([account_record("design"), account_record("research")], lambda: clock[0],
                          lambda record: quick.append(record["email"]) or [], calls=full)
    loader()
    assert full == ["design@example.com", "research@example.com"] and quick == []      # the full check covers it
    for _ in range(4):
        clock[0] += 60
        loader()
    assert quick == ["design@example.com"] * 4 and len(full) == 2                      # only the one in use
    clock[0] += 60
    loader()                                                                           # five minutes: all again
    assert len(full) == 4 and len(quick) == 4


def test_a_reload_within_the_minute_does_not_ask_google_again():
    clock, quick = [1000.0], []
    loader = quick_loader([account_record("design")], lambda: clock[0], lambda record: quick.append(1) or [])
    loader()
    clock[0] += 60
    loader()
    clock[0] += 20
    loader()                                                           # e.g. after a manual refresh
    assert quick == [1]


def test_the_quick_check_updates_the_limits_and_keeps_the_rest():
    clock, saved = [1000.0], []
    fresh = [{"display_name": "Gemini Models", "buckets": [bucket("gemini", "5h", 0.25)]}]
    record = account_record("design", tier="ULTRA")                 # as the last full check left it
    loader = ag.Loader(records=lambda: [record], active=lambda: None, app_active=lambda: "design@example.com",
                       unified=lambda: False, running=lambda: True, installed=lambda: True,
                       refresh=lambda r: dict(r["quota"]), refresh_limits=lambda r: fresh,
                       save_quota=lambda email, quota: saved.append((email, quota)), clock=lambda: clock[0])
    loader()
    clock[0] += 60
    (account,) = loader().accounts
    assert [(w.kind, w.pct) for w in account.windows] == [("five_hour", 75.0)]
    assert account.plan.label == "Ultra" and len(account.models) == 3            # plan and models stay
    email, quota = saved[-1]
    assert email == "design@example.com" and quota["quota_groups"] == fresh
    assert quota["subscription_tier"] == "ULTRA" and quota["models"] == record["quota"]["models"]


def test_a_quick_check_google_refuses_waits_for_the_next_full_check():
    clock, tries = [1000.0], []

    def refuse(record):
        tries.append(1)
        raise gemini_api.GeminiApiError("Google's quota service is busy (HTTP 429).")
    loader = quick_loader([account_record("design")], lambda: clock[0], refuse)
    loader()
    for _ in range(3):
        clock[0] += 60
        state = loader()
    assert tries == [1] and state.error is None                        # asked once, then left alone
    import error_log
    logged = error_log.log_path().read_text(encoding="utf-8")
    assert "quick check" in logged and "HTTP 429" in logged and "design@example.com" not in logged
    clock[0] += 120
    loader()                                                           # the full check ran: quick checks are back
    clock[0] += 60
    loader()
    assert tries == [1, 1]


def test_no_quick_check_without_an_account_in_use():
    clock, quick = [1000.0], []
    loader = quick_loader([account_record("design")], lambda: clock[0], lambda record: quick.append(1) or [],
                          active=None, app=None)
    loader()
    clock[0] += 60
    loader()
    assert quick == []


def test_the_model_list_is_kept_when_google_does_not_send_one():
    full = {"subscription_tier": "pro", "is_forbidden": False, "quota_groups": []}      # no "models" key
    loader = make_loader([account_record("design")], refresh=full)
    (account,) = loader().accounts
    assert [m.name for m in account.usable_models] == ["Gemini 3 Flash", "Gemini 4 Hydrogen (High)"]


def test_the_real_loader_checks_through_one_checker():
    loader = ag.Loader()
    assert loader.refresh.__self__ is loader.refresh_limits.__self__
    assert isinstance(loader.refresh.__self__, gemini_check.QuotaChecker)
