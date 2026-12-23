"""The manager-free Gemini backend: the Google API layer and the on-disk store.

No test makes a real network call or touches the real ~/.gemini: the API tests
inject a fake poster, and the store tests run against a temp folder (conftest
already redirects gemini_store's paths).
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import gemini_api  # noqa: E402
import gemini_store  # noqa: E402


# ---------- gemini_api ----------

def fake_poster(responses):
    """A poster that answers each v1internal method from `responses` (method -> (status, body))."""
    def poster(url, token, payload):
        method = url.rsplit(":", 1)[-1]
        status, body = responses[method]
        return gemini_api.Response(status, json.dumps(body))
    return poster


def test_fetch_quota_builds_a_record_the_parser_understands():
    poster = fake_poster({
        "loadCodeAssist": (200, {"paidTier": {"id": "g1-pro-tier"}}),
        "retrieveUserQuotaSummary": (200, {"groups": [{"displayName": "Gemini", "buckets": [
            {"bucketId": "5h", "window": "5h", "remainingFraction": 0.25, "resetTime": "2030-01-01T00:00:00Z"},
            {"bucketId": "w", "window": "weekly", "remainingFraction": 0.8, "resetTime": "2030-01-02T00:00:00Z"},
        ]}]}),
        "fetchAvailableModels": (200, {"models": {"gemini-4-high": {"displayName": "Gemini 4 (High)"}}}),
    })
    quota = gemini_api.fetch_quota("access", poster)
    assert quota["subscription_tier"] == "pro" and quota["is_forbidden"] is False
    assert quota["quota_groups"][0]["buckets"][0]["window"] == "5h"
    assert quota["models"][0]["display_name"] == "Gemini 4 (High)"

    import antigravity_data as ag       # the record drops straight into the existing parser
    record = {"id": "x", "email": "a@b.com", "name": "A", "quota": quota}
    (acct,) = ag.parse_accounts(json.dumps([record]))
    assert acct.plan.kind == "gemini_pro" and [w.kind for w in acct.windows] == ["five_hour", "seven_day"]
    assert acct.windows[0].pct == 75.0


def recording_poster(responses, sent):
    """fake_poster that also records (method, payload) for each call."""
    answer = fake_poster(responses)
    def poster(url, token, payload):
        sent.append((url.rsplit(":", 1)[-1], payload))
        return answer(url, token, payload)
    return poster


QUOTA_ANSWERS = {
    "retrieveUserQuotaSummary": (200, {"groups": []}),
    "fetchAvailableModels": (200, {"models": {}}),
}


def test_quota_and_models_are_asked_for_the_accounts_project():
    # Without the project Google answers with an empty default quota (0% used, resets 5h / 7d
    # from now), which is how every Gemini account came to show 0%.
    sent = []
    answers = {**QUOTA_ANSWERS, "loadCodeAssist": (200, {"paidTier": {"id": "g1-pro-tier"},
                                                       "cloudaicompanionProject": "proj-from-google"})}
    gemini_api.fetch_quota("access", recording_poster(answers, sent), project="proj-stored")
    payloads = dict(sent)
    assert payloads["retrieveUserQuotaSummary"] == {"project": "proj-from-google"}
    assert payloads["fetchAvailableModels"] == {"project": "proj-from-google"}


def test_the_stored_project_is_used_when_google_names_none():
    sent = []
    answers = {**QUOTA_ANSWERS, "loadCodeAssist": (200, {"cloudaicompanionProject": {"id": ""}})}
    gemini_api.fetch_quota("access", recording_poster(answers, sent), project="proj-stored")
    assert dict(sent)["retrieveUserQuotaSummary"] == {"project": "proj-stored"}
    sent.clear()
    answers = {**QUOTA_ANSWERS, "loadCodeAssist": (200, {"cloudaicompanionProject": {"id": "proj-obj"}})}
    gemini_api.fetch_quota("access", recording_poster(answers, sent))
    assert dict(sent)["fetchAvailableModels"] == {"project": "proj-obj"}


def test_no_test_can_send_anything_to_google():
    # conftest closes the one function every request goes through.
    with pytest.raises(RuntimeError, match="send a request to Google"):
        gemini_api.refresh_access_token("refresh")
    with pytest.raises(RuntimeError, match="send a request to Google"):
        gemini_api.fetch_quota("access")
    with pytest.raises(RuntimeError, match="send a request to Google"):
        gemini_api.fetch_groups("access", "project")


def test_refresh_quota_passes_the_logins_project():
    import antigravity_data as ag
    seen = []
    ag.refresh_quota({"email": "a@b.com"}, candidates=lambda r: [{"refresh_token": "r", "project_id": "p-1"}],
                     adopt=lambda e, t: None, refresh_token=lambda token: gemini_api.Renewed("access", 3600),
                     fetch=lambda access, project=None: seen.append((access, project)) or {})
    assert seen == [("access", "p-1")]


def test_quota_is_read_from_the_host_antigravity_uses_first():
    # Antigravity sends its requests (and so counts its usage) on the daily host; the production
    # host reports an untouched quota for the same account, which showed every account at 0%.
    hosts = []
    def poster(url, token, payload):
        hosts.append(url.split("/v1internal")[0])
        return gemini_api.Response(200, "{}")
    gemini_api.fetch_quota("access", poster)
    assert set(hosts) == {"https://daily-cloudcode-pa.googleapis.com"}


def test_the_other_host_is_asked_when_the_daily_one_is_busy():
    hosts = []
    def poster(url, token, payload):
        host = url.split("/v1internal")[0]
        hosts.append(host)
        return gemini_api.Response(503 if host == "https://daily-cloudcode-pa.googleapis.com" else 200, "{}")
    gemini_api.fetch_quota("access", poster)
    assert hosts[:2] == ["https://daily-cloudcode-pa.googleapis.com",
                         "https://daily-cloudcode-pa.sandbox.googleapis.com"]


def test_free_and_ultra_tiers_are_recognised():
    def tier_of(load_body):
        poster = fake_poster({"loadCodeAssist": (200, load_body),
                              "retrieveUserQuotaSummary": (200, {"groups": []}),
                              "fetchAvailableModels": (200, {"models": {}})})
        return gemini_api.fetch_quota("a", poster)["subscription_tier"]
    assert tier_of({"currentTier": {"id": "free-tier"}}) == "free"
    assert tier_of({"paidTier": {"id": "g1-ultra-tier"}}) == "ultra"
    assert tier_of({}) == "free"                         # nothing paid -> free


def test_a_403_marks_the_account_forbidden():
    poster = fake_poster({"loadCodeAssist": (403, {}), "retrieveUserQuotaSummary": (403, {}),
                          "fetchAvailableModels": (403, {})})
    assert gemini_api.fetch_quota("a", poster)["is_forbidden"] is True


def test_refresh_access_token_reads_the_new_token():
    resp = gemini_api.Response(200, json.dumps({"access_token": "new", "expires_in": 1800, "scope": "openid email"}))
    renewed = gemini_api.refresh_access_token("refresh", poster_form=lambda: resp)
    assert renewed == gemini_api.Renewed("new", 1800, "openid email")
    bare = gemini_api.Response(200, json.dumps({"access_token": "new", "scope": ["odd"]}))
    assert gemini_api.refresh_access_token("refresh", poster_form=lambda: bare) == gemini_api.Renewed("new", 3600, "")


def test_a_refused_refresh_raises_without_the_token():
    resp = gemini_api.Response(400, json.dumps({"error": "invalid_grant"}))
    with pytest.raises(gemini_api.GeminiApiError) as err:
        gemini_api.refresh_access_token("secret-refresh", poster_form=lambda: resp)
    assert "secret-refresh" not in str(err.value)


# ---------- gemini_store ----------

def _write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_store_seeds_from_the_leftover_manager_accounts():
    _write(gemini_store.tools_accounts_dir() / "one.json",
           {"id": "1", "email": "a@b.com", "name": "A", "token": {"refresh_token": "r1"}, "quota": {}})
    records = gemini_store.load_records()
    assert [r["email"] for r in records] == ["a@b.com"]
    assert (gemini_store.accounts_dir() / "a@b.com.json").exists()      # copied into our store


def test_store_picks_up_the_account_antigravity_is_signed_into():
    _write(gemini_store.gemini_dir() / "google_accounts.json", {"active": "live@b.com", "old": []})
    _write(gemini_store.gemini_dir() / "oauth_creds.json",
           {"access_token": "a", "refresh_token": "live-refresh", "id_token": "i", "token_type": "Bearer"})
    records = gemini_store.load_records()
    assert [r["email"] for r in records] == ["live@b.com"]
    assert gemini_store.active_email() == "live@b.com"
    assert gemini_store.record_for("live@b.com")["token"]["refresh_token"] == "live-refresh"


def test_the_antigravity_apps_own_sign_in_is_read_from_its_storage():
    assert gemini_store.app_email() is None                                   # no app storage
    storage = gemini_store.antigravity_app_dir() / "app_storage.json"
    _write(storage, {"agy.onboarding.lastLoginUsername": " App@B.com ", "other": 1})
    assert gemini_store.app_email() == "app@b.com"
    _write(storage, {"agy.onboarding.lastLoginUsername": "not-an-email"})
    assert gemini_store.app_email() is None
    storage.write_text("{broken", encoding="utf-8")
    assert gemini_store.app_email() is None


def test_a_unified_session_is_told_by_antigravitys_marker_file():
    assert not gemini_store.unified_session()
    _write(gemini_store.gemini_dir() / "antigravity-unified-session", "")
    assert gemini_store.unified_session()


def test_save_quota_keeps_the_token():
    _write(gemini_store.accounts_dir() / "a@b.com.json",
           {"id": "1", "email": "a@b.com", "token": {"refresh_token": "r"}, "quota": {}})
    gemini_store.save_quota("a@b.com", {"subscription_tier": "pro", "quota_groups": [], "models": []})
    rec = gemini_store.record_for("a@b.com")
    assert rec["quota"]["subscription_tier"] == "pro" and rec["token"]["refresh_token"] == "r"


def test_apply_switch_writes_the_login_into_dot_gemini():
    _write(gemini_store.accounts_dir() / "a@b.com.json",
           {"id": "1", "email": "a@b.com", "token": {"refresh_token": "r", "id_token": "i"}, "quota": {}})
    gemini_store.apply_switch("a@b.com", "fresh-access", 1_900_000_000)
    creds = json.loads((gemini_store.gemini_dir() / "oauth_creds.json").read_text(encoding="utf-8"))
    assert creds["access_token"] == "fresh-access" and creds["refresh_token"] == "r"
    assert gemini_store.active_email() == "a@b.com"


def test_delete_record_drops_only_our_copy():
    _write(gemini_store.accounts_dir() / "a@b.com.json", {"id": "1", "email": "a@b.com", "quota": {}})
    gemini_store.delete_record("a@b.com")
    assert not (gemini_store.accounts_dir() / "a@b.com.json").exists()


# ---------- a login that stops working is not allowed to hide one that works ----------

def _sign_in_antigravity(email, refresh):
    _write(gemini_store.gemini_dir() / "google_accounts.json", {"active": email, "old": []})
    _write(gemini_store.gemini_dir() / "oauth_creds.json",
           {"access_token": "a", "refresh_token": refresh, "id_token": "i", "token_type": "Bearer"})


def test_the_signed_in_login_never_replaces_a_stored_one():
    _write(gemini_store.accounts_dir() / "a@b.com.json",
           {"id": "1", "email": "a@b.com", "token": {"refresh_token": "stored"}, "quota": {}})
    _sign_in_antigravity("a@b.com", "cli")
    gemini_store.load_records()
    gemini_store.load_records()                                      # a second load adds nothing twice
    rec = gemini_store.record_for("a@b.com")
    assert rec["token"]["refresh_token"] == "stored"
    assert [t["refresh_token"] for t in rec["other_logins"]] == ["cli"]


def test_login_candidates_try_the_stored_then_the_other_then_the_managers_copy():
    _write(gemini_store.tools_accounts_dir() / "a.json",
           {"id": "1", "email": "A@b.com", "token": {"refresh_token": "manager"}, "quota": {}})
    record = {"email": "a@b.com", "token": {"refresh_token": "stored"},
              "other_logins": [{"refresh_token": "cli"}, {"refresh_token": "stored"}]}
    assert [t["refresh_token"] for t in gemini_store.login_candidates(record)] == ["stored", "cli", "manager"]
    assert gemini_store.login_candidates({"email": "x@b.com"}) == []


def test_adopt_token_makes_the_working_login_the_stored_one():
    _write(gemini_store.accounts_dir() / "a@b.com.json",
           {"id": "1", "email": "a@b.com", "token": {"refresh_token": "dead", "project_id": "p"},
            "other_logins": [{"refresh_token": "good"}], "quota": {"subscription_tier": "pro"}})
    gemini_store.adopt_token("a@b.com", {"refresh_token": "good"})
    rec = gemini_store.record_for("a@b.com")
    assert rec["token"] == {"refresh_token": "good", "project_id": "p"}
    assert [t["refresh_token"] for t in rec["other_logins"]] == ["dead"]
    assert rec["quota"] == {"subscription_tier": "pro"}


def test_refresh_quota_falls_back_to_a_login_that_works_and_keeps_it():
    import antigravity_data as ag
    adopted, asked = [], []

    def refresh_token(token):
        asked.append(token)
        if token != "good":
            raise gemini_api.GeminiApiError("Google would not refresh this login (invalid_grant).")
        return gemini_api.Renewed("access-good", 3600)

    record = {"email": "a@b.com", "token": {"refresh_token": "dead"}}
    quota = ag.refresh_quota(record, candidates=lambda r: [{"refresh_token": "dead"}, {"refresh_token": "good"}],
                             adopt=lambda email, token: adopted.append((email, token["refresh_token"])),
                             refresh_token=refresh_token, fetch=lambda access, project=None: {"for": access})
    assert quota == {"for": "access-good"} and asked == ["dead", "good"]
    assert adopted == [("a@b.com", "good")]


def test_refresh_quota_does_not_adopt_the_login_it_already_has():
    import antigravity_data as ag
    adopted = []
    quota = ag.refresh_quota({"email": "a@b.com", "token": {"refresh_token": "ok"}},
                             candidates=lambda r: [{"refresh_token": "ok"}], adopt=lambda e, t: adopted.append(e),
                             refresh_token=lambda token: gemini_api.Renewed("access", 3600), fetch=lambda access, project=None: {"ok": True})
    assert quota == {"ok": True} and adopted == []


def test_refresh_quota_raises_the_last_reason_when_no_login_works():
    import antigravity_data as ag

    def refused(token):
        raise gemini_api.GeminiApiError(f"refused ({token[:1]})")

    with pytest.raises(gemini_api.GeminiApiError, match=r"refused \(b\)"):
        ag.refresh_quota({"email": "a@b.com"}, candidates=lambda r: [{"refresh_token": "a"}, {"refresh_token": "b"}],
                         adopt=lambda e, t: None, refresh_token=refused, fetch=lambda access, project=None: {})
    assert ag.refresh_quota({"email": "a@b.com"}, candidates=lambda r: [], adopt=lambda e, t: None) is None


def test_a_refused_refresh_names_googles_reason_but_not_the_token():
    resp = gemini_api.Response(400, json.dumps({"error": "invalid_grant", "error_description": "Bad Request"}))
    with pytest.raises(gemini_api.GeminiApiError) as err:
        gemini_api.refresh_access_token("secret-refresh", poster_form=lambda: resp)
    assert "invalid_grant" in str(err.value) and "secret-refresh" not in str(err.value)


def test_quota_falls_back_to_the_daily_sandbox_not_production():
    # Production reports different (wrong) Gemini numbers for the same account, so it is never asked.
    hosts = []
    def poster(url, token, payload):
        host = url.split("/v1internal")[0]
        hosts.append(host)
        return gemini_api.Response(503 if host == "https://daily-cloudcode-pa.googleapis.com" else 200, "{}")
    gemini_api.fetch_quota("access", poster)
    assert "https://cloudcode-pa.googleapis.com" not in hosts
    assert "https://daily-cloudcode-pa.sandbox.googleapis.com" in hosts


@pytest.mark.parametrize("body,reason", [
    ({"error": {"status": "PERMISSION_DENIED", "message": "VALIDATION_REQUIRED: verify your account"}},
     "Google wants you to verify this account"),
    ({"error": {"message": "User location is not supported for the API use."}}, "not available in your region"),
    ({"error": {"message": "This account is not eligible for Antigravity."}}, "not eligible for Antigravity"),
    ({"error": {"message": "TOS_VIOLATION"}}, "Google has suspended this account"),
    ({"error": {"message": "Something else"}}, "Google refused this account (403)"),
])
def test_a_403_keeps_googles_reason(body, reason):
    poster = fake_poster({"loadCodeAssist": (200, {}), "retrieveUserQuotaSummary": (403, body),
                          "fetchAvailableModels": (403, body)})
    quota = gemini_api.fetch_quota("access", poster)
    assert quota["is_forbidden"] is True and reason in quota["forbidden_reason"]

    import antigravity_data as ag
    (acct,) = ag.parse_accounts(json.dumps([{"id": "x", "email": "a@b.com", "quota": quota}]))
    assert reason in acct.blocked


def test_googles_verify_link_is_kept_and_nothing_else_is():
    body = json.dumps({"error": {"message": "VALIDATION_REQUIRED", "details": [{"metadata": {
        "validation_url": "https://accounts.google.com/signin/continue?sarp=1&scc=1"}}]}})
    poster = fake_poster({"loadCodeAssist": (200, {}), "retrieveUserQuotaSummary": (403, json.loads(body)),
                          "fetchAvailableModels": (200, {})})
    quota = gemini_api.fetch_quota("access", poster)
    assert quota["verify_url"] == "https://accounts.google.com/signin/continue?sarp=1&scc=1"
    assert gemini_api.verify_url('see "https://evil.example.com/google.com" now') is None
    assert gemini_api.verify_url("https://google.com.evil.example/x") is None
    assert gemini_api.verify_url(r"https://accounts.google.com/a?x=1&y=2") == "https://accounts.google.com/a?x=1&y=2"

    import antigravity_data as ag
    (acct,) = ag.parse_accounts(json.dumps([{"id": "x", "email": "a@b.com", "quota": quota}]))
    assert acct.verify_url == quota["verify_url"]
    tampered = {**quota, "verify_url": "https://evil.example.com/"}       # a store edited by hand
    (acct,) = ag.parse_accounts(json.dumps([{"id": "x", "email": "a@b.com", "quota": tampered}]))
    assert acct.verify_url is None


# ---------- a removed account stays removed ----------

def test_a_removed_account_is_not_copied_back_from_the_managers_leftovers():
    _write(gemini_store.tools_accounts_dir() / "one.json",
           {"id": "1", "email": "Gone@b.com", "token": {"refresh_token": "r1"}, "quota": {}})
    assert [r["email"] for r in gemini_store.load_records()] == ["Gone@b.com"]
    gemini_store.delete_record("Gone@b.com")
    assert gemini_store.load_records() == []
    assert gemini_store.load_records() == []                          # and not on the next load either


def test_a_removed_account_is_not_picked_up_again_from_the_signed_in_login():
    _sign_in_antigravity("gone@b.com", "cli")
    assert [r["email"] for r in gemini_store.load_records()] == ["gone@b.com"]
    gemini_store.delete_record("gone@b.com")
    assert gemini_store.load_records() == []


def test_signing_in_again_brings_a_removed_account_back():
    _write(gemini_store.tools_accounts_dir() / "one.json",
           {"id": "1", "email": "back@b.com", "token": {"refresh_token": "r1"}, "quota": {}})
    gemini_store.load_records()
    gemini_store.delete_record("back@b.com")
    gemini_store.add_login("back@b.com", {"refresh_token": "fresh"}, {})
    (record,) = gemini_store.load_records()
    assert record["email"] == "back@b.com" and record["token"]["refresh_token"] == "fresh"
