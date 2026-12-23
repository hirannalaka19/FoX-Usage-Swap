"""Switching the Antigravity app's account by rewriting its login, against a fake credential store."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import antigravity_login as login  # noqa: E402
import gemini_store  # noqa: E402

NOW = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)


class FakeStore:
    """A Credential Manager with one entry; `broken` makes writes not stick."""

    def __init__(self, doc: dict | None = None, broken: bool = False) -> None:
        self.entries: dict[str, tuple[str, bytes]] = {}
        self.broken, self.writes = broken, 0
        if doc is not None:
            self.entries[login.TARGET] = (login.USER, json.dumps(doc).encode("utf-8"))

    def read(self, target: str) -> bytes | None:
        entry = self.entries.get(target)
        return entry[1] if entry else None

    def write(self, target: str, user: str, blob: bytes) -> None:
        self.writes += 1
        if self.broken and self.writes == 1:
            return                                         # the first write silently does not stick
        self.entries[target] = (user, blob)

    def doc(self) -> dict:
        return json.loads(self.entries[login.TARGET][1])


def antigravity_doc(email="old@example.com", refresh="old-refresh") -> dict:
    return {"token": {"access_token": "old-access", "token_type": "Bearer", "refresh_token": refresh,
                      "expiry": "2026-12-12T18:30:00.0000000+05:30"},
            "auth_method": "consumer", "unified": True, "id_token_email": email, "writer_id": "w" * 43}


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_the_login_is_written_in_antigravitys_own_format():
    store = FakeStore(antigravity_doc())
    login.switch_app("New@Example.com", "new-access", "new-refresh", 3600, store=store, now=NOW)
    doc = store.doc()
    assert doc["id_token_email"] == "new@example.com" and doc["auth_method"] == "consumer" and doc["unified"]
    assert doc["token"] == {"access_token": "new-access", "token_type": "Bearer", "refresh_token": "new-refresh",
                            "expiry": "2026-12-12T19:00:00.000000Z"}
    assert len(doc["writer_id"]) == 43 and doc["writer_id"] != "w" * 43
    assert store.entries[login.TARGET][0] == "antigravity-unified"
    assert login.current_email(store=store) == "new@example.com"


def test_the_replaced_login_is_backed_up_and_kept_to_switch_back_to():
    store = FakeStore(antigravity_doc())
    login.switch_app("new@example.com", "a", "new-refresh", 3600, store=store, now=NOW)
    backup = json.loads(gemini_store.read_sealed(login.backup_path()))
    assert backup["id_token_email"] == "old@example.com"
    assert "old-refresh" not in login.backup_path().read_text(encoding="utf-8")      # sealed, not plain text
    kept = gemini_store.record_for("old@example.com")
    assert kept["token"]["refresh_token"] == "old-refresh"           # FoX can switch back to it


def test_a_known_account_keeps_antigravitys_login_as_another_to_try():
    _write(gemini_store.accounts_dir() / "old@example.com.json",
           {"id": "old@example.com", "email": "old@example.com", "token": {"refresh_token": "fox-refresh"}, "quota": {}})
    login.switch_app("new@example.com", "a", "new-refresh", 3600, store=FakeStore(antigravity_doc()), now=NOW)
    record = gemini_store.record_for("old@example.com")
    assert record["token"]["refresh_token"] == "fox-refresh"
    assert [t["refresh_token"] for t in record["other_logins"]] == ["old-refresh"]


def test_a_removed_account_is_not_brought_back_by_a_switch():
    gemini_store.delete_record("old@example.com")
    login.switch_app("new@example.com", "a", "new-refresh", 3600, store=FakeStore(antigravity_doc()), now=NOW)
    assert gemini_store.record_for("old@example.com") is None


def test_the_app_remembers_the_new_account_by_name():
    storage = gemini_store.antigravity_app_dir() / "app_storage.json"
    _write(storage, {"agy.onboarding.lastLoginUsername": "old@example.com", "keep": "this"})
    login.switch_app("new@example.com", "a", "r", 3600, store=FakeStore(antigravity_doc()), now=NOW)
    data = json.loads(storage.read_text(encoding="utf-8"))
    assert data == {"agy.onboarding.lastLoginUsername": "new@example.com", "keep": "this"}
    assert gemini_store.app_email() == "new@example.com"


def test_a_write_that_does_not_stick_puts_the_old_login_back():
    store = FakeStore(antigravity_doc(), broken=True)
    with pytest.raises(login.AppLoginError, match="left as it was"):
        login.switch_app("new@example.com", "a", "new-refresh", 3600, store=store, now=NOW)
    assert store.doc()["id_token_email"] == "old@example.com" and store.writes == 2


def test_writing_the_same_login_again_keeps_the_backup_of_the_account_before_it():
    store = FakeStore(antigravity_doc())
    login.switch_app("new@example.com", "a", "new-refresh", 3600, store=store, now=NOW)
    login.switch_app("new@example.com", "b", "new-refresh", 3600, store=store, now=NOW)      # "Open again"
    assert json.loads(gemini_store.read_sealed(login.backup_path()))["id_token_email"] == "old@example.com"
    assert store.doc()["token"]["access_token"] == "b"


def test_a_settings_file_antigravity_holds_open_does_not_fail_the_switch(monkeypatch):
    import error_log

    def held(_email):
        raise PermissionError(13, "in use by another program")
    monkeypatch.setattr(gemini_store, "set_app_email", held)
    store = FakeStore(antigravity_doc())
    login.switch_app("new@example.com", "a", "new-refresh", 3600, store=store, now=NOW)
    assert store.doc()["id_token_email"] == "new@example.com"
    logged = error_log.log_path().read_text(encoding="utf-8")
    assert "app_storage.json" in logged and "new@example.com" not in logged


def test_a_file_another_program_holds_for_a_moment_is_written_after_it_lets_go(monkeypatch):
    storage = gemini_store.antigravity_app_dir() / "app_storage.json"
    _write(storage, {"keep": "this"})
    real_replace, waits = gemini_store.os.replace, []

    def replace(tmp, path):
        if len(waits) < 2:
            raise PermissionError(13, "in use by another program")
        real_replace(tmp, path)
    monkeypatch.setattr(gemini_store.os, "replace", replace)
    monkeypatch.setattr(gemini_store.time, "sleep", waits.append)
    gemini_store.set_app_email("new@example.com")
    assert len(waits) == 2 and gemini_store.app_email() == "new@example.com"
    monkeypatch.setattr(gemini_store.os, "replace", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "held")))
    with pytest.raises(PermissionError):
        gemini_store.set_app_email("other@example.com")
    assert [p.name for p in storage.parent.iterdir()] == ["app_storage.json"]        # nothing left behind


def test_a_first_switch_works_without_an_old_login():
    store = FakeStore()
    login.switch_app("new@example.com", "a", "r", 3600, store=store, now=NOW)
    assert store.doc()["id_token_email"] == "new@example.com" and not login.backup_path().exists()


def test_tests_never_reach_the_real_credential_manager():
    with pytest.raises(RuntimeError, match="real Credential Manager"):
        login.windows_store()
