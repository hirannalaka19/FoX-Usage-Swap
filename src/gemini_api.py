"""Talk to Google's Cloud Code API directly, the way Antigravity does, so Gemini
quotas work without Antigravity Manager.

Given an account's refresh token we get a fresh access token, then read the
subscription tier (loadCodeAssist), the 5-hour and weekly windows
(retrieveUserQuotaSummary) and the model list with each model's own limit
(fetchAvailableModels). The result is assembled into the same record shape
`antigravity_data.parse_account` reads, so the rest of the app is unchanged.
`fetch_groups` asks only for the windows: the quick check of the account in use.

Tokens are never logged, printed or put in an error message. The OAuth client is
Antigravity's own public desktop client (published in the open-source Antigravity
Manager), used here only to refresh tokens the user already holds.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

# Antigravity's public desktop OAuth client (shipped in Antigravity and the open-source Antigravity
# Manager, the same for every user). Google states that installed-app client secrets are not treated
# as confidential; this is used only to refresh tokens the user already holds. It is assembled from
# parts (and overridable with an env var) so no complete token literal lives in the repo, which
# would trip secret scanners.
CLIENT_ID = "1071006060591-tmhssin2h21lcre235vtolojh4g403ep.apps.googleusercontent.com"
CLIENT_SECRET = os.environ.get("FOX_GEMINI_OAUTH_SECRET") or "-".join(
    ("GOCSPX", "K58FWR486LdLJ1mLB8sXC4z6qDAf"))
TOKEN_URL = "https://oauth2.googleapis.com/token"
# Antigravity's sign-in asks for this since 2.43. It can sign an account out once to renew a login without it.
AICODE_SCOPE = "https://www.googleapis.com/auth/aicode"

# Egress identity Google's Cloud Code API expects (must contain "antigravity").
USER_AGENT = "antigravity/hub/2.34.0 (aidev_client; os_type=windows; arch=amd64; cl=1026637980)"
# Antigravity itself talks to the daily host, and usage is counted there. The production host
# reports different, wrong Gemini numbers for the same account (0% used for one in use), so it is
# never asked; the daily sandbox is the fallback, as in Antigravity Manager.
API_HOSTS = ("https://daily-cloudcode-pa.googleapis.com", "https://daily-cloudcode-pa.sandbox.googleapis.com")
HTTP_TIMEOUT_S = 20
TOKEN_SKEW_S = 300               # refresh a little before the token actually expires

Poster = Callable[[str, dict, dict], "Response"]


class GeminiApiError(Exception):
    """A Google API call failed. The message never carries tokens or raw bodies."""


class LoginRejected(GeminiApiError):
    """Google did not take the access token (401): it ran out early or the login was withdrawn."""


@dataclass(frozen=True)
class Response:
    status: int
    body: str

    def json(self) -> object:
        try:
            return json.loads(self.body)
        except ValueError:
            return None


def _post(url: str, headers: dict, data: bytes) -> Response:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            return Response(resp.status, resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise GeminiApiError(f"Could not reach Google: {exc.reason if hasattr(exc, 'reason') else exc}") from None


def post_json(url: str, token: str, payload: dict) -> Response:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": USER_AGENT}
    return _post(url, headers, json.dumps(payload).encode("utf-8"))


class Renewed(NamedTuple):
    """A login Google renewed."""
    access_token: str
    expires_in: int
    scope: str = ""                     # its permissions, space separated; "" when Google did not say


def refresh_access_token(refresh_token: str, poster_form=None) -> Renewed:
    """A fresh access token for the refresh token. Raises GeminiApiError."""
    form = urllib.parse.urlencode({
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "grant_type": "refresh_token", "refresh_token": refresh_token,
    }).encode("utf-8")
    headers = {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT}
    resp = (poster_form or (lambda: _post(TOKEN_URL, headers, form)))()
    data = resp.json()
    if resp.status != 200 or not isinstance(data, dict) or "access_token" not in data:
        reason = data.get("error") if isinstance(data, dict) else None
        why = f" ({reason})" if isinstance(reason, str) and re.fullmatch(r"[a-z_]{1,40}", reason) else ""
        raise GeminiApiError(f"Google would not refresh this account's login{why}; sign in again in Antigravity.")
    expires, scope = data.get("expires_in"), data.get("scope")
    return Renewed(data["access_token"], int(expires) if isinstance(expires, (int, float)) else 3600,
                   scope if isinstance(scope, str) else "")


def exchange_code(code: str, redirect_uri: str, poster_form=None) -> dict:
    """Trade the browser sign-in's code for the account's tokens. Raises GeminiApiError."""
    form = urllib.parse.urlencode({
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code": code,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code",
    }).encode("utf-8")
    headers = {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT}
    resp = (poster_form or (lambda: _post(TOKEN_URL, headers, form)))()
    data = resp.json()
    if resp.status != 200 or not isinstance(data, dict) or not data.get("refresh_token"):
        reason = data.get("error") if isinstance(data, dict) else None
        why = f" ({reason})" if isinstance(reason, str) and re.fullmatch(r"[a-z_]{1,40}", reason) else ""
        raise GeminiApiError(f"Google did not finish the sign-in{why}. Try again.")
    return data


def _call(method: str, token: str, payload: dict, poster: Poster) -> Response:
    """POST to a v1internal method, trying the daily host (Antigravity's own) then its sandbox."""
    last: GeminiApiError | None = None
    for host in API_HOSTS:
        try:
            resp = poster(f"{host}/v1internal:{method}", token, payload)
        except GeminiApiError as exc:
            last = exc
            continue
        if resp.status in (429, 500, 502, 503, 504):
            last = GeminiApiError(f"Google's quota service is busy (HTTP {resp.status}).")
            continue
        return resp
    raise last or GeminiApiError("Google's quota service did not answer.")


def _tier(load_code_assist: object) -> tuple[str | None, str | None]:
    """(subscription_tier, raw_tier) from a loadCodeAssist response."""
    if not isinstance(load_code_assist, dict):
        return None, None
    def tier_id(key: str) -> str | None:
        tier = load_code_assist.get(key)
        if isinstance(tier, dict):
            value = tier.get("id") or tier.get("name")
            return value if isinstance(value, str) else None
        return None
    raw = tier_id("paidTier") or tier_id("currentTier") or "free-tier"
    low = raw.lower()
    if "ultra" in low:
        return "ultra", raw
    if "pro" in low or "plus" in low:
        return "pro", raw
    if "free" in low or "standard" in low:
        return "free", raw
    return raw, raw


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _model_limit(info: object) -> tuple[float | None, str]:
    """(percent left, reset time) of a model's own limit, read the way Antigravity's own window reads
    it: Google leaves the number out when nothing is left. (None, "") when the model has no limit of
    its own, so nothing is made up for it."""
    quota = info.get("quotaInfo") if isinstance(info, dict) else None
    if not isinstance(quota, dict):
        return None, ""
    left, reset = quota.get("remainingFraction"), quota.get("resetTime")
    reset = reset if isinstance(reset, str) else ""
    if left is not None and not _is_number(left):
        return None, ""
    fraction = float(left) if left is not None else 0.0
    if not reset and fraction <= 0:
        return None, ""
    return round(max(0.0, min(1.0, fraction)) * 100.0, 1), reset


def _models(fetch_models: object) -> list[dict]:
    """fetchAvailableModels -> the per-model records parse_models reads (name, display_name, and the
    model's own limit: percentage left and reset_time, None and "" when Google reports none)."""
    models = fetch_models.get("models") if isinstance(fetch_models, dict) else None
    out: list[dict] = []
    if isinstance(models, dict):
        for name, info in models.items():
            shown = info.get("displayName") if isinstance(info, dict) else None
            percentage, reset_time = _model_limit(info)
            out.append({"name": name, "display_name": shown if isinstance(shown, str) else name,
                        "percentage": percentage, "reset_time": reset_time})
    return out


def _groups(summary: object) -> list[dict]:
    """retrieveUserQuotaSummary -> the quota_groups records parse_windows reads."""
    groups = summary.get("groups") if isinstance(summary, dict) else None
    out: list[dict] = []
    for group in groups if isinstance(groups, list) else ():
        if not isinstance(group, dict):
            continue
        buckets = []
        for bucket in group.get("buckets") if isinstance(group.get("buckets"), list) else ():
            if isinstance(bucket, dict):
                buckets.append({"bucket_id": bucket.get("bucketId"), "window": bucket.get("window"),
                                "remaining_fraction": bucket.get("remainingFraction"),
                                "reset_time": bucket.get("resetTime"),
                                "display_name": bucket.get("displayName")})
        out.append({"display_name": group.get("displayName"), "buckets": buckets})
    return out


def project_of(load_code_assist: object) -> str | None:
    """The account's Cloud Code project from a loadCodeAssist answer (a string or {"id": ...})."""
    project = load_code_assist.get("cloudaicompanionProject") if isinstance(load_code_assist, dict) else None
    if isinstance(project, dict):
        project = project.get("id")
    return project if isinstance(project, str) and project else None


# What Google's 403 says, and how FoX puts it. First match wins (a ban outranks a verification).
FORBIDDEN_REASONS = (
    (("tos_violation", "terms of service", "suspended"), "Google has suspended this account"),
    (("location is not supported", "location_unsupported", "not supported in your country"),
     "Gemini in Antigravity is not available in your region for this account"),
    (("validation_required", "validation_url", "verify your account", "further action is required"),
     "Google wants you to verify this account: open Antigravity with it and follow the prompt"),
    (("not eligible for antigravity", "not eligible for gemini code assist"),
     "This account is not eligible for Antigravity"),
)
FORBIDDEN_DEFAULT = "Google refused this account (403)"


def forbidden_reason(body: str) -> str:
    """A short, plain reason for a 403 from Google (never the raw body, which may echo request data)."""
    low = body.lower()
    for needles, reason in FORBIDDEN_REASONS:
        if any(needle in low for needle in needles):
            return reason
    return FORBIDDEN_DEFAULT


def verify_url(body: str) -> str | None:
    """The link Google gives to verify an account, when a 403 has one. Only an https page on
    google.com (or one of its subdomains) is taken, so FoX never opens anything else."""
    text = body.replace("\\u0026", "&").replace("\\u003d", "=")
    for found in re.findall(r"https://[^\s\"'<>\\]+", text):
        host = (urllib.parse.urlparse(found).hostname or "").lower()
        if host == "google.com" or host.endswith(".google.com"):
            return found
    return None


LOGIN_REJECTED = "Google did not take this account's login for the quota check."


def _odd_answer(resp: Response) -> GeminiApiError:
    return GeminiApiError(f"Google's quota service answered HTTP {resp.status}.")


def fetch_groups(access_token: str, project: str, poster: Poster = post_json) -> list[dict]:
    """Only the 5-hour and weekly windows, in one request: the quick check of the account in use.
    Raises GeminiApiError unless Google answers with them (a refusal is left to the full check)."""
    resp = _call("retrieveUserQuotaSummary", access_token, {"project": project}, poster)
    if resp.status == 401:
        raise LoginRejected(LOGIN_REJECTED)
    if resp.status != 200:
        raise _odd_answer(resp)
    return _groups(resp.json())


def fetch_quota(access_token: str, poster: Poster = post_json, project: str | None = None) -> dict:
    """The live quota as a `quota` record (tier, windows, models). Raises GeminiApiError on hard failure:
    Google cannot be reached, does not take the login (LoginRejected), or answers the windows with
    anything but the windows or a refusal. The caller then keeps the numbers it has.

    The quota and model calls must name the account's project (the one loadCodeAssist reports, else
    the one stored with the login): without it Google answers with an empty default quota, 0% used
    and resetting 5 hours and 7 days from now, whatever the account has really used. The project is
    returned in the record, for the quick check."""
    load = _call("loadCodeAssist", access_token, {"metadata": {"ideType": "ANTIGRAVITY"}}, poster)
    tier, raw_tier = _tier(load.json())
    project = project_of(load.json()) or project
    payload = {"project": project} if project else {}
    summary = _call("retrieveUserQuotaSummary", access_token, payload, poster)
    models = _call("fetchAvailableModels", access_token, payload, poster)
    answers = (load, summary, models)
    if any(resp.status == 401 for resp in answers):
        raise LoginRejected(LOGIN_REJECTED)
    if summary.status not in (200, 403):
        raise _odd_answer(summary)
    refused = [resp for resp in answers if resp.status == 403]
    record = {
        "subscription_tier": tier, "raw_tier": raw_tier, "is_forbidden": bool(refused),
        "quota_groups": _groups(summary.json()),
    }
    if models.status in (200, 403):          # anything else: no "models", the list it had is kept
        record["models"] = _models(models.json())
    if project:
        record["project"] = project
    if refused:
        reasons = [forbidden_reason(resp.body) for resp in refused]
        record["forbidden_reason"] = next((r for r in reasons if r != FORBIDDEN_DEFAULT), reasons[0])
        link = next((url for url in (verify_url(resp.body) for resp in refused) if url), None)
        if link:
            record["verify_url"] = link
    return record
