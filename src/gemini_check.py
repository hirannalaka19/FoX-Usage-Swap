"""Ask Google for a Gemini account's limits, without asking for more than is needed.

An access token is good for about an hour, so it is kept (in memory only) and used again
until shortly before it runs out, instead of asking Google for a new one at every check.
The account in use is checked every minute with one request (`limits`); every account is
checked in full every few minutes (`full`).

Each time Google renews a login it also names what that login may do. That is noted with
the login in the store, and every login of an account is asked for it once, so the app can
say before a switch that an account needs a new sign-in. Tokens are never logged or shown.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import gemini_api
import gemini_store
from gemini_api import Renewed

Candidates = Callable[[dict], list[dict]]
Adopt = Callable[[str, dict], None]
Renew = Callable[[str], Renewed]


def _key(refresh_token: str) -> str:
    """Stands for a login in the checker's own tables, so they hold no token."""
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


def _email(record: object) -> str | None:
    email = record.get("email") if isinstance(record, dict) else None
    return email if isinstance(email, str) else None


def _project(record: dict, login: dict) -> str | None:
    """The account's Cloud Code project: stored with the login, or kept from the last full check."""
    quota = record.get("quota") if isinstance(record.get("quota"), dict) else {}
    for found in (login.get("project_id"), quota.get("project")):
        if isinstance(found, str) and found:
            return found
    return None


def first_renewed(record: dict, candidates: Candidates, adopt: Adopt, renew: Renew) -> tuple[dict, Renewed] | None:
    """The first of the account's logins that Google renews, with what Google gave for it; when it is
    not the stored one it becomes the stored one. None when the account has no login. Raises the last
    GeminiApiError when Google renews none of them."""
    last: gemini_api.GeminiApiError | None = None
    for index, login in enumerate(candidates(record)):
        try:
            renewed = renew(login["refresh_token"])
        except gemini_api.GeminiApiError as exc:
            last = exc
            continue
        email = _email(record)
        if index > 0 and email is not None:
            adopt(email, login)
        return login, renewed
    if last is not None:
        raise last
    return None


def refresh_quota(record: dict,
                  candidates: Candidates | None = None,
                  adopt: Adopt | None = None,
                  refresh_token: Renew | None = None,
                  fetch: Callable[..., dict] | None = None) -> dict | None:
    """Fetch fresh quota for one stored account from Google. None when it has no saved login.

    Every login known for the account is tried, the stored one first; when another one is the one
    Google accepts it becomes the stored login. Raises the last GeminiApiError when none works."""
    found = first_renewed(record, candidates or gemini_store.login_candidates, adopt or gemini_store.adopt_token,
                          refresh_token or gemini_api.refresh_access_token)
    if found is None:
        return None
    login, renewed = found
    return (fetch or gemini_api.fetch_quota)(renewed.access_token, project=_project(record, login))


@dataclass
class QuotaChecker:
    """Checks accounts with Google, reusing each login's access token while it lasts.

    The defaults call through `gemini_api` and `gemini_store` at run time, so tests can redirect them."""
    renew: Renew = lambda refresh_token: gemini_api.refresh_access_token(refresh_token)
    candidates: Candidates = lambda record: gemini_store.login_candidates(record)
    adopt: Adopt = lambda email, login: gemini_store.adopt_token(email, login)
    note: Callable[[str, str, str], None] = lambda email, refresh_token, scope: gemini_store.note_scope(
        email, refresh_token, scope)
    fetch: Callable[..., dict] = lambda access, project=None: gemini_api.fetch_quota(access, project=project)
    fetch_groups: Callable[[str, str], list[dict]] = lambda access, project: gemini_api.fetch_groups(access, project)
    clock: Callable[[], float] = time.monotonic
    _kept: dict[str, tuple[Renewed, float]] = field(default_factory=dict, init=False, repr=False)
    _asked: set[str] = field(default_factory=set, init=False, repr=False)

    def _access(self, refresh_token: str) -> Renewed:
        """What Google gave for this login: the kept one while it lasts, else a new one."""
        key = _key(refresh_token)
        kept = self._kept.get(key)
        if kept is not None and self.clock() < kept[1]:
            return kept[0]
        self._asked.add(key)
        renewed = self.renew(refresh_token)
        self._kept[key] = (renewed, self.clock() + renewed.expires_in - gemini_api.TOKEN_SKEW_S)
        return renewed

    def _forget(self, refresh_token: str) -> None:
        self._kept.pop(_key(refresh_token), None)

    def _note(self, record: dict, login: dict, renewed: Renewed) -> None:
        """Keep what Google says this login may do, in the store and in the record being shown."""
        email = _email(record)
        if email is None or not renewed.scope or login.get("scope") == renewed.scope:
            return
        login["scope"] = renewed.scope
        self.note(email, login["refresh_token"], renewed.scope)

    def _usable(self, record: dict) -> tuple[dict, Renewed] | None:
        found = first_renewed(record, self.candidates, self.adopt, self._access)
        if found is not None:
            self._note(record, *found)
        return found

    def _learn(self, record: dict) -> None:
        """Ask Google once what each of the account's other logins may do. A login Google refuses is
        not asked again in this run of the app."""
        for login in self.candidates(record):
            if login.get("scope") or _key(login["refresh_token"]) in self._asked:
                continue
            try:
                self._note(record, login, self._access(login["refresh_token"]))
            except gemini_api.GeminiApiError:
                continue

    def full(self, record: dict) -> dict | None:
        """The account's tier, limits and models. None when it has no saved login. Raises GeminiApiError."""
        found = self._usable(record)
        if found is None:
            return None
        login, renewed = found
        project = _project(record, login)
        try:
            quota = self.fetch(renewed.access_token, project=project)
        except gemini_api.LoginRejected:                 # the kept token ran out early: ask once more
            self._forget(login["refresh_token"])
            quota = self.fetch(self._access(login["refresh_token"]).access_token, project=project)
        self._learn(record)
        return quota

    def limits(self, record: dict) -> list[dict] | None:
        """Only the account's limits, in one request. None when its project is not known yet (Google
        then answers with an untouched default) or it has no login. Raises GeminiApiError."""
        logins = self.candidates(record)
        if not logins or _project(record, logins[0]) is None:
            return None
        found = self._usable(record)
        if found is None:
            return None
        login, renewed = found
        project = _project(record, login) or _project(record, logins[0])
        try:
            return self.fetch_groups(renewed.access_token, project)
        except gemini_api.LoginRejected:
            self._forget(login["refresh_token"])
            raise
