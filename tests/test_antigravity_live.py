"""Switching Antigravity while it stays open: which versions follow a changed login, and seeing in
Antigravity's log that it did. No test starts Antigravity or reads its real log."""

import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import antigravity_live as live  # noqa: E402
import gemini_store  # noqa: E402

REAL_VERSION = live.version                # conftest answers "unknown" for every other test
ASKED = "I1223 18:43:00.827939 84 http_helpers.go:850] URL: https://example.com/v1internal:loadCodeAssist Trace: 0x1\n"
OTHER = "I1223 18:43:01.435415 80 http_helpers.go:850] URL: https://example.com/v1internal:fetchAvailableModels\n"


class Clock:
    """Time that only moves when someone sleeps; `then` runs at a given moment."""

    def __init__(self) -> None:
        self.now, self.events = 0.0, []

    def at(self, moment: float, action) -> None:
        self.events.append((moment, action))

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        due = [action for moment, action in self.events if moment <= self.now]
        self.events = [(moment, action) for moment, action in self.events if moment > self.now]
        for action in due:
            action()


def log_file() -> Path:
    path = gemini_store.antigravity_app_dir() / "logs" / "language_server.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def add(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)


# ---------- which versions ----------

@pytest.mark.parametrize(("version", "follows"), [
    ((2, 43), True), ((2, 50), True), ((3, 0), True), ((2, 42), False), ((1, 99), False), (None, False),
])
def test_only_versions_that_follow_a_changed_login_are_switched_while_open(monkeypatch, version, follows):
    monkeypatch.setattr(live, "version", lambda: version)
    assert live.follows_login() is follows


@pytest.mark.skipif(os.name != "nt", reason="reads a Windows program's version stamp")
def test_the_version_is_read_from_the_program(monkeypatch, tmp_path):
    shutil.copy(Path(sys.base_prefix) / "python.exe", tmp_path / "Antigravity.exe")
    monkeypatch.setattr(gemini_store, "antigravity_program_dir", lambda: tmp_path)
    assert REAL_VERSION() == sys.version_info[:2]


def test_the_version_is_unknown_without_the_program_or_its_stamp(monkeypatch, tmp_path):
    monkeypatch.setattr(gemini_store, "antigravity_program_dir", lambda: tmp_path)
    assert REAL_VERSION() is None
    (tmp_path / "Antigravity.exe").write_bytes(b"not a program")
    assert REAL_VERSION() is None
    monkeypatch.setattr(gemini_store, "antigravity_program_dir", lambda: None)
    assert REAL_VERSION() is None


# ---------- did it follow ----------

def test_antigravity_followed_when_it_asks_google_about_its_account_again():
    path, clock = log_file(), Clock()
    add(path, ASKED)                                          # from before the switch: does not count
    since = live.mark()
    clock.at(3.0, lambda: add(path, OTHER))
    clock.at(5.0, lambda: add(path, ASKED))
    assert live.followed(since, timeout=20, clock=clock.time, sleep=clock.sleep)
    assert 5.0 <= clock.now < 6.0


def test_nothing_new_in_the_log_means_it_was_not_seen_to_follow():
    path, clock = log_file(), Clock()
    add(path, ASKED)
    since = live.mark()
    clock.at(3.0, lambda: add(path, OTHER))
    assert not live.followed(since, timeout=10, clock=clock.time, sleep=clock.sleep)
    assert 10.0 <= clock.now < 11.0


def test_a_log_started_anew_is_read_from_its_beginning():
    path, clock = log_file(), Clock()
    add(path, OTHER * 40)
    since = live.mark()
    clock.at(2.0, lambda: path.write_text(ASKED, encoding="utf-8"))      # Antigravity restarted
    assert live.followed(since, timeout=10, clock=clock.time, sleep=clock.sleep)


def test_a_missing_log_is_waited_for_and_never_an_error():
    clock = Clock()
    since = live.mark()
    assert since.size == 0
    assert not live.followed(since, timeout=1, clock=clock.time, sleep=clock.sleep)
    clock.at(clock.now + 1, lambda: add(log_file(), ASKED))
    assert live.followed(since, timeout=5, clock=clock.time, sleep=clock.sleep)
