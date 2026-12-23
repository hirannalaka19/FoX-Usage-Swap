"""Sign a Gemini account in with the browser.

FoX opens Google's sign-in page in the default browser. Google sends the browser
back to a one-time address on this PC (http://127.0.0.1:<random port>/oauth-callback)
that only FoX listens on, with a code FoX trades for the account's login. The
login is kept in FoX's Gemini store, like the accounts it already has, and the
account's quota is read right away. Nothing is switched.

The `state` value checked on the way back makes sure the answer belongs to this
sign-in. A sign-in that is still waiting can be dropped (`dropped`), so starting
another one does not have to wait for it: closing Google's page tells FoX nothing.
Tokens are never logged or shown.
"""

from __future__ import annotations

import base64
import http.server
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from collections.abc import Callable

import gemini_api
import gemini_store

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
CALLBACK_PATH = "/oauth-callback"
LOGIN_TIMEOUT_S = 300            # how long FoX waits for the browser sign-in
WAIT_STEP_S = 0.2                # how often a waiting sign-in looks whether it was dropped
SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/cclog",
    "https://www.googleapis.com/auth/experimentsandconfigs",
    gemini_api.AICODE_SCOPE,
)
DONE_PAGE = ("<!doctype html><meta charset=utf-8><title>FoX Usage Swap</title>"
             "<body style='font-family:Segoe UI,sans-serif;background:#0d0e10;color:#eee;padding:48px'>"
             "<h2>{title}</h2><p>{text}</p><p>You can close this tab.</p></body>")


class GeminiLoginError(Exception):
    """The browser sign-in did not give FoX a usable account; the message says why."""


class SignInDropped(GeminiLoginError):
    """The sign-in was dropped while it waited for Google's answer: another one took its place."""


def auth_url(redirect_uri: str, state: str, hint: str | None = None) -> str:
    """Google's sign-in page for this sign-in. `hint`: the account to offer first (its email)."""
    query = {
        "client_id": gemini_api.CLIENT_ID, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
        "include_granted_scopes": "true", "state": state,
    }
    if hint:
        query["login_hint"] = hint
    return AUTH_URL + "?" + urllib.parse.urlencode(query)


def email_from_id_token(id_token: object) -> str:
    """The account's email from the id_token Google returned with the login (straight from Google
    over TLS, so its signature need not be checked here)."""
    try:
        payload = str(id_token).split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        email = data["email"]
    except (IndexError, ValueError, KeyError, TypeError):
        raise GeminiLoginError("Google did not say which account signed in. Try again.") from None
    if not isinstance(email, str) or "@" not in email:
        raise GeminiLoginError("Google did not say which account signed in. Try again.")
    return email.strip().lower()


class _Callback(http.server.BaseHTTPRequestHandler):
    """Answers the one redirect from Google; anything else gets a 404."""

    def do_GET(self) -> None:  # noqa: N802 (http.server's name)
        url = urllib.parse.urlparse(self.path)
        if url.path != CALLBACK_PATH:
            self.send_error(404)
            return
        query = urllib.parse.parse_qs(url.query)
        self.server.answer = {key: values[0] for key, values in query.items() if values}  # type: ignore[attr-defined]
        ok = "code" in self.server.answer  # type: ignore[attr-defined]
        page = DONE_PAGE.format(title="Signed in" if ok else "Sign-in not finished",
                                text="FoX Usage Swap is adding the Gemini account." if ok
                                else "Go back to FoX Usage Swap and try again.")
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.server.got_answer.set()  # type: ignore[attr-defined]

    def log_message(self, *args: object) -> None:
        pass                                # the query holds the code: never print it


def _wait_for_answer(open_browser: Callable[[str], object], timeout: float, hint: str | None = None,
                     dropped: threading.Event | None = None) -> tuple[dict, str, str]:
    """Open the sign-in page and wait for Google's redirect. Returns (answer, redirect_uri, state).
    Raises SignInDropped as soon as `dropped` is set."""
    server = http.server.HTTPServer(("127.0.0.1", 0), _Callback)
    server.answer, server.got_answer = {}, threading.Event()  # type: ignore[attr-defined]
    redirect_uri = f"http://127.0.0.1:{server.server_address[1]}{CALLBACK_PATH}"
    state = secrets.token_urlsafe(24)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    try:
        if open_browser(auth_url(redirect_uri, state, hint)) is False:
            raise GeminiLoginError("Could not open the browser for the Google sign-in.")
        deadline = time.monotonic() + timeout
        while not server.got_answer.wait(WAIT_STEP_S):  # type: ignore[attr-defined]
            if dropped is not None and dropped.is_set():
                raise SignInDropped("This Google sign-in was replaced by a newer one.")
            if time.monotonic() >= deadline:
                raise GeminiLoginError("The Google sign-in was not finished in time. Try again.")
        return server.answer, redirect_uri, state  # type: ignore[attr-defined]
    finally:
        server.shutdown()
        server.server_close()


def sign_in(open_browser: Callable[[str], object] | None = None,
            exchange: Callable[[str, str], dict] | None = None,
            fetch: Callable[..., dict] | None = None,
            save: Callable[[str, dict, dict], None] | None = None,
            timeout: float = LOGIN_TIMEOUT_S, hint: str | None = None,
            dropped: threading.Event | None = None) -> str:
    """Run the whole browser sign-in; returns the email of the account added. Raises GeminiLoginError.
    `hint`: the email of the account to sign in (Google offers it first; another can still be chosen).
    `dropped`: set it to give this sign-in up while it waits for the browser (raises SignInDropped).
    The defaults are looked up at call time, so tests can block the real browser and Google."""
    open_browser = open_browser or webbrowser.open
    exchange = exchange or gemini_api.exchange_code
    fetch = fetch or gemini_api.fetch_quota
    save = save or gemini_store.add_login
    answer, redirect_uri, state = _wait_for_answer(open_browser, timeout, hint, dropped)
    if not secrets.compare_digest(str(answer.get("state", "")), state):
        raise GeminiLoginError("The sign-in answer did not match this sign-in. Try again.")
    if "error" in answer:
        raise GeminiLoginError(f"Google did not sign the account in ({answer['error'][:40]}).")
    code = answer.get("code")
    if not code:
        raise GeminiLoginError("Google sent no sign-in code. Try again.")
    try:
        token = exchange(code, redirect_uri)
    except gemini_api.GeminiApiError as exc:
        raise GeminiLoginError(str(exc)) from None
    email = email_from_id_token(token.get("id_token"))
    stored = {key: token[key] for key in gemini_store.LOGIN_KEYS if isinstance(token.get(key), str)}
    try:
        quota = fetch(token["access_token"])
    except gemini_api.GeminiApiError:
        quota = {}                           # the login is good: its limits come with the next check
    save(email, stored, quota)
    return email
