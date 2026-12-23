"""Signing a Gemini account in with the browser (Google's loopback OAuth flow).

No test talks to Google: the browser is a fake that calls FoX's local callback
the way Google's redirect would, and the code exchange and quota are fakes.
"""

import base64
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import gemini_login  # noqa: E402
import gemini_store  # noqa: E402


def id_token(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"head.{payload}.sig"


def test_the_sign_in_page_asks_for_offline_access_with_antigravitys_scopes():
    url = gemini_login.auth_url("http://127.0.0.1:5000/oauth-callback", "st4te")
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query["redirect_uri"] == ["http://127.0.0.1:5000/oauth-callback"] and query["state"] == ["st4te"]
    assert query["access_type"] == ["offline"] and query["prompt"] == ["consent"]
    assert "https://www.googleapis.com/auth/cloud-platform" in query["scope"][0].split()
    assert "https://www.googleapis.com/auth/aicode" in query["scope"][0].split()      # asked for since 2.43
    assert query["client_id"][0].endswith(".apps.googleusercontent.com")


def test_the_email_is_read_from_the_id_token():
    assert gemini_login.email_from_id_token(id_token("New@Example.com")) == "new@example.com"
    with pytest.raises(gemini_login.GeminiLoginError):
        gemini_login.email_from_id_token("not-a-token")


def browser_that(answer):
    """A fake browser: instead of showing Google, it calls FoX's callback with `answer(state)`."""
    def open_browser(url):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        redirect, state = query["redirect_uri"][0], query["state"][0]
        with urllib.request.urlopen(f"{redirect}?{urllib.parse.urlencode(answer(state))}", timeout=5) as resp:
            assert resp.status == 200
        return True
    return open_browser


def test_sign_in_adds_the_account_with_its_login_and_fresh_quota():
    exchanged = []

    def exchange(code, redirect_uri):
        exchanged.append((code, redirect_uri.startswith("http://127.0.0.1:")))
        return {"access_token": "acc", "refresh_token": "ref", "id_token": id_token("new@example.com"),
                "expires_in": 3600, "token_type": "Bearer"}

    email = gemini_login.sign_in(open_browser=browser_that(lambda state: {"state": state, "code": "c0de"}),
                                 exchange=exchange, fetch=lambda access, project=None: {"subscription_tier": "pro"},
                                 timeout=5)
    assert email == "new@example.com" and exchanged == [("c0de", True)]
    record = gemini_store.record_for("new@example.com")
    assert record["token"]["refresh_token"] == "ref" and record["quota"]["subscription_tier"] == "pro"


def test_a_sign_in_for_a_known_account_offers_that_account():
    url = gemini_login.auth_url("http://127.0.0.1:5000/oauth-callback", "st4te", "design@example.com")
    assert urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["login_hint"] == ["design@example.com"]
    assert "login_hint" not in gemini_login.auth_url("http://127.0.0.1:5000/oauth-callback", "st4te")


def signed_in_token(**extra):
    return {"access_token": "acc", "refresh_token": "ref", "id_token": id_token("new@example.com"),
            "expires_in": 3600, "token_type": "Bearer", **extra}


def test_the_sign_in_keeps_what_the_new_login_may_do():
    opened, scope = [], "openid https://www.googleapis.com/auth/aicode"
    answer = browser_that(lambda state: {"state": state, "code": "c0de"})
    gemini_login.sign_in(open_browser=lambda url: opened.append(url) or answer(url),
                         exchange=lambda code, redirect: signed_in_token(scope=scope),
                         fetch=lambda access, project=None: {"subscription_tier": "pro"}, timeout=5,
                         hint="new@example.com")
    stored = gemini_store.record_for("new@example.com")["token"]
    assert stored["scope"] == scope and "expires_in" not in stored
    assert "login_hint=new%40example.com" in opened[0]


def test_a_sign_in_is_kept_when_its_limits_cannot_be_read_yet():
    def no_limits(access, project=None):
        raise gemini_login.gemini_api.GeminiApiError("Google's quota service answered HTTP 500.")
    gemini_store.add_login("new@example.com", {"refresh_token": "old"},
                           {"subscription_tier": "ultra", "models": [{"name": "m"}]})
    email = gemini_login.sign_in(open_browser=browser_that(lambda state: {"state": state, "code": "c0de"}),
                                 exchange=lambda code, redirect: signed_in_token(), fetch=no_limits, timeout=5)
    record = gemini_store.record_for("new@example.com")
    assert email == "new@example.com" and record["token"]["refresh_token"] == "ref"
    assert record["quota"]["subscription_tier"] == "ultra"            # the limits it had are still there
    assert [t["refresh_token"] for t in record["other_logins"]] == ["old"]


def test_a_sign_in_google_does_not_finish_is_still_an_error():
    def refused(code, redirect):
        raise gemini_login.gemini_api.GeminiApiError("Google did not finish the sign-in (invalid_grant). Try again.")
    with pytest.raises(gemini_login.GeminiLoginError, match="invalid_grant"):
        gemini_login.sign_in(open_browser=browser_that(lambda state: {"state": state, "code": "c0de"}),
                             exchange=refused, fetch=lambda access, project=None: pytest.fail("no login to read with"),
                             timeout=5)
    assert gemini_store.record_for("new@example.com") is None


def test_a_new_sign_in_keeps_a_model_list_google_did_not_send_this_time():
    gemini_store.add_login("a@example.com", {"refresh_token": "old"},
                           {"subscription_tier": "pro", "models": [{"name": "m"}]})
    gemini_store.add_login("a@example.com", {"refresh_token": "new"}, {"subscription_tier": "ultra", "quota_groups": []})
    quota = gemini_store.record_for("a@example.com")["quota"]
    assert quota["subscription_tier"] == "ultra" and quota["models"] == [{"name": "m"}]


def test_a_waiting_sign_in_can_be_dropped_at_once():
    dropped, opened = threading.Event(), []

    def closed_without_an_answer(url):
        opened.append(url)
        dropped.set()                        # the next sign-in starts while this page got no answer
        return True
    started = time.monotonic()
    with pytest.raises(gemini_login.SignInDropped):
        gemini_login.sign_in(open_browser=closed_without_an_answer, timeout=60, dropped=dropped,
                             exchange=lambda code, redirect: pytest.fail("there is no code to trade"))
    assert time.monotonic() - started < 5                      # not after the minute it would have waited
    redirect = urllib.parse.parse_qs(urllib.parse.urlparse(opened[0]).query)["redirect_uri"][0]
    with pytest.raises(OSError):                               # its one-time address is closed again
        urllib.request.urlopen(f"{redirect}?state=late", timeout=2)
    assert issubclass(gemini_login.SignInDropped, gemini_login.GeminiLoginError)


def test_a_sign_in_that_is_not_dropped_still_gets_its_answer():
    email = gemini_login.sign_in(open_browser=browser_that(lambda state: {"state": state, "code": "c0de"}),
                                 exchange=lambda code, redirect: signed_in_token(),
                                 fetch=lambda access, project=None: {}, timeout=5, dropped=threading.Event())
    assert email == "new@example.com"


def test_a_callback_with_the_wrong_state_is_refused():
    with pytest.raises(gemini_login.GeminiLoginError, match="did not match"):
        gemini_login.sign_in(open_browser=browser_that(lambda state: {"state": "forged", "code": "c"}),
                             exchange=lambda c, r: pytest.fail("must not exchange"), timeout=5)


def test_a_cancelled_sign_in_says_so():
    with pytest.raises(gemini_login.GeminiLoginError, match="access_denied"):
        gemini_login.sign_in(open_browser=browser_that(lambda state: {"state": state, "error": "access_denied"}),
                             exchange=lambda c, r: pytest.fail("must not exchange"), timeout=5)


def test_a_sign_in_nobody_finishes_times_out():
    with pytest.raises(gemini_login.GeminiLoginError, match="not finished"):
        gemini_login.sign_in(open_browser=lambda url: True, exchange=lambda c, r: {}, timeout=0.3)


def test_signing_in_again_makes_the_new_login_the_stored_one():
    gemini_store.add_login("a@example.com", {"refresh_token": "old"}, {})
    gemini_store.add_login("A@example.com", {"refresh_token": "new"}, {"subscription_tier": "pro"})
    record = gemini_store.record_for("a@example.com")
    assert record["token"]["refresh_token"] == "new"
    assert [t["refresh_token"] for t in record["other_logins"]] == ["old"]
    assert record["quota"]["subscription_tier"] == "pro"
