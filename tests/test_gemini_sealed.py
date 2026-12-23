"""Saved Gemini logins are sealed for this Windows account (win_seal, gemini_store).

conftest swaps Windows' own protection for a stand-in that is the same on every system, so the
store is tested the way it runs in the app. Windows' own is tried here, on Windows only. Every
login in this file is made up; no test reads the real store.
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ag_auto  # noqa: E402
import antigravity_data as ag  # noqa: E402
import antigravity_login as login  # noqa: E402
import error_log  # noqa: E402
import gemini_store  # noqa: E402
import test_antigravity as agt  # noqa: E402
import test_app_window as base  # noqa: E402
import win_seal  # noqa: E402
from test_antigravity import NOW, raw_account  # noqa: E402
from test_gemini_cards import DESIGN, RESEARCH, cli_state, limits_app, texts_of  # noqa: E402
from ui_ag_card import LOCKED_PROBLEM  # noqa: E402

make_app = base.make_app
EMAIL = "a@example.com"
LOGIN = {"access_token": "access-SECRET", "refresh_token": "refresh-SECRET", "id_token": "id-SECRET"}
OLDER = {"refresh_token": "older-SECRET", "scope": "openid"}


def account_file(email: str = EMAIL) -> Path:
    return gemini_store.accounts_dir() / f"{email}.json"


def on_disk(email: str = EMAIL) -> dict:
    return json.loads(account_file(email).read_text(encoding="utf-8"))


def write_plain(email: str = EMAIL, **record) -> None:
    """An account file as versions before the sealing wrote it."""
    path = account_file(email)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": email, "email": email, "quota": {}, **record}), encoding="utf-8")


def another_windows_account(monkeypatch) -> None:
    """From here on nothing sealed opens, as with files brought over from another PC or Windows account."""
    monkeypatch.setattr(win_seal, "unseal", lambda sealed: None)


def logged() -> str:
    path = error_log.log_path()
    return path.read_text(encoding="utf-8") if path.exists() else ""


# ---------- Windows' own protection ----------

@pytest.mark.skipif(os.name != "nt", reason="Windows' own data protection")
def test_windows_seals_a_text_and_gives_it_back_only_whole(real_seal):
    seal, unseal = real_seal
    text = json.dumps({"token": LOGIN, "note": "naïve ✓"})
    sealed = seal(text)
    assert sealed and "SECRET" not in sealed and sealed != seal(text)        # not the text, and never twice the same
    assert unseal(sealed) == text
    assert unseal(sealed[:-8] + "AAAAAAA=") is None                           # a damaged value does not open


def test_values_that_were_never_sealed_do_not_open(real_seal):
    _seal, unseal = real_seal
    assert unseal("not base64 !!") is None and unseal("") is None and unseal(None) is None


def test_nothing_is_sealed_where_windows_protection_is_missing(real_seal, monkeypatch):
    seal, unseal = real_seal
    monkeypatch.setattr(win_seal, "_windows", lambda: None)
    assert seal("a text") is None and unseal("AAAA") is None


def test_an_empty_text_is_not_sealed(real_seal):
    seal, _unseal = real_seal
    assert seal("") is None


# ---------- account files ----------

def test_a_saved_account_file_holds_no_login_in_plain_text():
    gemini_store.add_login(EMAIL, LOGIN, {"subscription_tier": "pro"})
    gemini_store.remember_login(EMAIL, OLDER)
    text = account_file().read_text(encoding="utf-8")
    assert "SECRET" not in text and "token" not in on_disk() and "other_logins" not in on_disk()
    assert on_disk()["email"] == EMAIL and on_disk()["quota"]["subscription_tier"] == "pro"     # still readable
    record = gemini_store.record_for(EMAIL)
    assert record["token"] == LOGIN and record["other_logins"] == [{"refresh_token": "older-SECRET"}]
    assert gemini_store.SEALED_KEY not in record and not gemini_store.locked(record)


def test_every_change_to_an_account_keeps_its_logins_sealed():
    gemini_store.add_login(EMAIL, LOGIN, {})
    gemini_store.save_quota(EMAIL, {"subscription_tier": "ultra"})
    gemini_store.note_scope(EMAIL, "refresh-SECRET", "openid aicode")
    gemini_store.remember_login(EMAIL, OLDER)
    gemini_store.adopt_token(EMAIL, {"refresh_token": "older-SECRET"})
    assert "SECRET" not in account_file().read_text(encoding="utf-8")
    record = gemini_store.record_for(EMAIL)
    assert record["token"]["refresh_token"] == "older-SECRET" and record["quota"]["subscription_tier"] == "ultra"
    assert [t.get("scope") for t in record["other_logins"]] == ["openid aicode"]


def test_plain_files_from_an_older_version_are_sealed_at_the_first_look():
    write_plain(token=LOGIN, other_logins=[OLDER], quota={"subscription_tier": "pro"})
    (record,) = gemini_store.load_records()
    assert record["token"] == LOGIN and record["other_logins"] == [OLDER]
    text = account_file().read_text(encoding="utf-8")
    assert "SECRET" not in text and gemini_store.SEALED_KEY in on_disk()
    assert on_disk()["quota"] == {"subscription_tier": "pro"}
    (again,) = gemini_store.load_records()
    assert again == record and account_file().read_text(encoding="utf-8") == text       # sealed once, then left
    assert logged() == ""


def test_an_account_without_a_login_is_left_as_it_is():
    write_plain()
    (record,) = gemini_store.load_records()
    assert on_disk() == {"id": EMAIL, "email": EMAIL, "quota": {}} and not gemini_store.locked(record)


def test_where_windows_cannot_seal_the_logins_stay_as_they_were(monkeypatch):
    monkeypatch.setattr(win_seal, "seal", lambda text: None)
    write_plain(token=LOGIN)
    before = account_file().read_text(encoding="utf-8")
    (record,) = gemini_store.load_records()
    assert record["token"] == LOGIN and account_file().read_text(encoding="utf-8") == before   # not written again
    gemini_store.add_login("b@example.com", LOGIN, {})
    assert on_disk("b@example.com")["token"] == LOGIN                       # saved, readable, as before
    gemini_store.load_records()
    assert logged().count(gemini_store.PLAIN_NOTE) == 1 and "SECRET" not in logged()       # said once


def test_a_seal_that_does_not_open_again_is_not_trusted(monkeypatch):
    monkeypatch.setattr(win_seal, "unseal", lambda sealed: "something else")
    gemini_store.add_login(EMAIL, LOGIN, {})
    assert on_disk()["token"] == LOGIN and gemini_store.SEALED_KEY not in on_disk()


def test_a_file_that_cannot_be_written_now_is_sealed_at_a_later_look(monkeypatch):
    write_plain(token=LOGIN)
    real_write = gemini_store._write_json

    def refuse(path, value):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(gemini_store, "_write_json", refuse)
    (record,) = gemini_store.load_records()
    assert record["token"] == LOGIN and on_disk()["token"] == LOGIN          # still read, still plain
    assert "could not be encrypted on disk yet: Permission denied" in logged()
    monkeypatch.setattr(gemini_store, "_write_json", real_write)
    gemini_store.load_records()
    assert "SECRET" not in account_file().read_text(encoding="utf-8")


# ---------- logins that cannot be opened ----------

def test_logins_sealed_for_another_windows_account_count_as_no_login(monkeypatch):
    gemini_store.add_login(EMAIL, LOGIN, {"subscription_tier": "pro"})
    another_windows_account(monkeypatch)
    record = gemini_store.record_for(EMAIL)
    assert "token" not in record and gemini_store.locked(record) and gemini_store.login_candidates(record) == []
    (loaded,) = gemini_store.load_records()
    gemini_store.load_records()
    assert ag.parse_account(loaded).locked and ag.parse_account(loaded).plan is not None      # the rest still shows
    assert logged().count(gemini_store.LOCKED_NOTE) == 1 and EMAIL not in logged()             # said once, no name
    with pytest.raises(gemini_store.GeminiStoreError, match="no saved login"):
        gemini_store.apply_switch(EMAIL, "access", 1_900_000_000)


def test_logins_that_cannot_be_opened_are_kept_through_everything_automatic(monkeypatch):
    gemini_store.add_login(EMAIL, LOGIN, {})
    sealed = on_disk()[gemini_store.SEALED_KEY]
    real_unseal = win_seal.unseal
    another_windows_account(monkeypatch)
    gemini_store.save_quota(EMAIL, {"subscription_tier": "pro"})
    gemini_store.note_scope(EMAIL, "refresh-SECRET", "openid")
    for name, value in (("google_accounts.json", {"active": EMAIL}),
                        ("oauth_creds.json", {"refresh_token": "cli-SECRET", "access_token": "a"})):
        path = gemini_store.gemini_dir() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
    gemini_store.load_records()                     # the standalone CLI's login is not put in their place
    assert on_disk()[gemini_store.SEALED_KEY] == sealed and "token" not in on_disk()
    assert on_disk()["quota"]["subscription_tier"] == "pro"
    monkeypatch.setattr(win_seal, "unseal", real_unseal)                   # Windows opens them again
    assert gemini_store.record_for(EMAIL)["token"] == LOGIN


def test_a_new_sign_in_takes_the_place_of_logins_that_cannot_be_opened(monkeypatch):
    gemini_store.add_login(EMAIL, LOGIN, {"subscription_tier": "pro"})
    real_unseal = win_seal.unseal
    another_windows_account(monkeypatch)
    monkeypatch.setattr(gemini_store, "_seal", lambda text: win_seal.seal(text))     # sealing itself still works
    gemini_store.add_login(EMAIL, {"refresh_token": "new-SECRET"}, {})
    monkeypatch.setattr(win_seal, "unseal", real_unseal)
    record = gemini_store.record_for(EMAIL)
    assert record["token"] == {"refresh_token": "new-SECRET"} and record["other_logins"] == []
    assert record["quota"]["subscription_tier"] == "pro" and not gemini_store.locked(record)
    assert "SECRET" not in account_file().read_text(encoding="utf-8")


def test_a_damaged_sealed_value_counts_as_no_login():
    gemini_store.add_login(EMAIL, LOGIN, {})
    account_file().write_text(json.dumps({**on_disk(), gemini_store.SEALED_KEY: "test-seal:!!!"}), encoding="utf-8")
    assert gemini_store.locked(gemini_store.record_for(EMAIL))
    sealed_list = win_seal.seal(json.dumps(["not", "a", "record"]))
    account_file().write_text(json.dumps({**on_disk(), gemini_store.SEALED_KEY: sealed_list}), encoding="utf-8")
    assert gemini_store.locked(gemini_store.record_for(EMAIL))


# ---------- the copy of Antigravity's replaced login ----------

def test_a_kept_text_is_sealed_and_read_back():
    path = gemini_store.login_backup_path()
    gemini_store.write_sealed(path, json.dumps({"token": LOGIN}))
    assert "SECRET" not in path.read_text(encoding="utf-8")
    assert json.loads(gemini_store.read_sealed(path)) == {"token": LOGIN}
    assert gemini_store.read_sealed(path.with_name("missing.json")) is None


def test_a_kept_text_stays_plain_where_windows_cannot_seal(monkeypatch):
    monkeypatch.setattr(win_seal, "seal", lambda text: None)
    path = gemini_store.login_backup_path()
    gemini_store.write_sealed(path, '{"token": "plain"}')
    assert path.read_text(encoding="utf-8") == '{"token": "plain"}'
    assert gemini_store.read_sealed(path) == '{"token": "plain"}'


def test_a_plain_copy_from_an_older_version_is_sealed_at_the_first_look():
    path = login.backup_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    old = json.dumps({"token": LOGIN, "id_token_email": "old@example.com"})
    path.write_text(old, encoding="utf-8")
    gemini_store.load_records()
    text = path.read_text(encoding="utf-8")
    assert "SECRET" not in text and gemini_store.read_sealed(path) == old
    gemini_store.load_records()
    assert path.read_text(encoding="utf-8") == text                         # sealed once, then left


def test_a_kept_text_that_cannot_be_opened_reads_as_nothing(monkeypatch):
    path = gemini_store.login_backup_path()
    gemini_store.write_sealed(path, "a text")
    another_windows_account(monkeypatch)
    assert gemini_store.read_sealed(path) is None


# ---------- what the app shows ----------

def locked_raw(name: str) -> dict:
    """An account as the store gives it when its sealed logins do not open."""
    raw = {key: value for key, value in raw_account(name).items() if key not in gemini_store.LOGIN_FIELDS}
    return {**raw, gemini_store.SEALED_KEY: "sealed-for-another-windows-account"}


def test_an_account_whose_logins_cannot_be_opened_is_never_switched_to_by_itself():
    design, research = raw_account("design", five_left=0.02), locked_raw("research")
    state = cli_state(design, research)
    assert state.by_email("research@example.com").locked
    assert ag.recommend(state, NOW) is None                                 # not the best next
    assert ag_auto.pick_target(state, NOW, 95.0) is None                    # not for auto-switch
    assert ag_auto.decide(state, NOW, 95.0, None).action != "switch"
    with_room = cli_state(design, research, raw_account("alpha"))
    assert ag.recommend(with_room, NOW).email == "alpha@example.com"


def test_a_card_says_to_sign_in_again_when_its_logins_cannot_be_opened(make_app, tmp_path, monkeypatch):
    app = limits_app(make_app, tmp_path, monkeypatch, locked_raw("design"), locked_raw("research"))
    for key in (DESIGN, RESEARCH):                                          # also on the account in use
        card = app.rows[key]
        assert card.view.problem is LOCKED_PROBLEM and "Sign in again" in texts_of(card)
        assert card.find_withtag("relogin")


def test_a_switch_to_an_account_whose_logins_cannot_be_opened_offers_the_sign_in(make_app, tmp_path, monkeypatch):
    import gemini_login
    hints = []
    monkeypatch.setattr(gemini_login, "sign_in", lambda hint=None, dropped=None: hints.append(hint) or hint)
    app = limits_app(make_app, tmp_path, monkeypatch, raw_account("design"), locked_raw("research"))
    app._ask_ag_switch(app.antigravity.by_email("research@example.com"))
    (dialog,) = base.dialogs(app)
    text = agt.dialog_text(dialog)
    assert "cannot be opened on this Windows account" in text and "Nothing is switched" in text
    assert app.switch_calls == []
    dialog._confirm()                                                       # "Sign in with Google"
    agt.base_pump(app, lambda: hints == ["research@example.com"] and not app.ag_signing_in)
    assert app.switch_calls == []


# ---------- the store with Windows' own protection ----------

@pytest.mark.skipif(os.name != "nt", reason="Windows' own data protection")
def test_the_store_seals_and_reads_back_with_windows_own_protection(real_seal, monkeypatch):
    seal, unseal = real_seal
    monkeypatch.setattr(win_seal, "seal", seal)
    monkeypatch.setattr(win_seal, "unseal", unseal)
    write_plain(token=LOGIN, other_logins=[OLDER], quota={"subscription_tier": "pro"})
    path = login.backup_path()
    path.write_text(json.dumps({"token": LOGIN}), encoding="utf-8")
    (record,) = gemini_store.load_records()
    assert record["token"] == LOGIN and record["other_logins"] == [OLDER]
    assert "SECRET" not in account_file().read_text(encoding="utf-8") and "SECRET" not in path.read_text("utf-8")
    assert set(on_disk()) == {"id", "email", "quota", gemini_store.SEALED_KEY}
    gemini_store.save_quota(EMAIL, {"subscription_tier": "ultra"})
    gemini_store.add_login("b@example.com", {"refresh_token": "second-SECRET"}, {})
    records = {r["email"]: r for r in gemini_store.load_records()}
    assert records[EMAIL]["token"] == LOGIN and records[EMAIL]["quota"]["subscription_tier"] == "ultra"
    assert records["b@example.com"]["token"] == {"refresh_token": "second-SECRET"}
    assert json.loads(gemini_store.read_sealed(path)) == {"token": LOGIN}
    assert logged() == ""
