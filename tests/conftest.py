"""Shared test setup.

No test may reach the real `cswap`: a real switch, sign-in or removal changes
the account Claude Code is using on the machine running the tests. Every call
to cswap goes through `find_cswap`, so it is closed off here for all tests; a
test that needs a path patches `find_cswap` itself.

The same goes for Gemini accounts: nothing reads the real store, calls Google or
touches `~/.gemini`. `gemini_store.antigravity_installed` answers "not installed"
so the default loader stays quiet, and `gemini_store` IO is pointed at a temp
folder; a test that needs accounts injects its own `load_antigravity`. The one
function that sends anything to Google (`gemini_api._post`) is closed as well.
"""

import gc
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import antigravity_data  # noqa: E402
import antigravity_live  # noqa: E402
import antigravity_login  # noqa: E402
import cswap_actions  # noqa: E402
import cswap_data  # noqa: E402
import cswap_tools  # noqa: E402
import cswap_version  # noqa: E402
import error_log  # noqa: E402
import gemini_api  # noqa: E402
import gemini_login  # noqa: E402
import gemini_store  # noqa: E402

CSWAP_USERS = (cswap_data, cswap_actions, cswap_tools, cswap_version)


def _no_real_cswap() -> str:
    raise cswap_data.CswapError("Tests must not run the real cswap.")


@pytest.fixture(autouse=True)
def block_real_cswap(monkeypatch):
    for module in CSWAP_USERS:
        monkeypatch.setattr(module, "find_cswap", _no_real_cswap)
    monkeypatch.setattr(gemini_store, "antigravity_installed", lambda: False)


@pytest.fixture(autouse=True)
def isolate_gemini_store(monkeypatch, tmp_path):
    """No test reads or writes the real Gemini store or Antigravity's ~/.gemini files."""
    monkeypatch.setattr(gemini_store, "data_dir", lambda: tmp_path / "store")
    monkeypatch.setattr(gemini_store, "gemini_dir", lambda: tmp_path / "dot-gemini")
    monkeypatch.setattr(gemini_store, "tools_accounts_dir", lambda: tmp_path / "tools" / "accounts")
    monkeypatch.setattr(gemini_store, "antigravity_app_dir", lambda: tmp_path / "antigravity-app")
    monkeypatch.setattr(antigravity_login, "windows_store", _no_real_credentials)
    monkeypatch.setattr(antigravity_data, "open_antigravity", lambda: None)   # never start the real app
    monkeypatch.setattr(gemini_store, "antigravity_running", lambda: False)
    monkeypatch.setattr(antigravity_live, "version", lambda: None)            # the installed one does not matter


def _no_real_credentials():
    raise RuntimeError("a test tried to reach the real Credential Manager (Antigravity's login)")


def _no_real_browser(url):
    raise RuntimeError("a test tried to open the real browser for a Google sign-in")


def _no_real_google(url, headers, data):
    raise RuntimeError("a test tried to send a request to Google")


@pytest.fixture(autouse=True)
def block_real_google_sign_in(monkeypatch):
    """No test opens the browser, trades a sign-in code with Google or sends Google anything else."""
    monkeypatch.setattr(gemini_login.webbrowser, "open", _no_real_browser)
    monkeypatch.setattr(gemini_login.gemini_api, "exchange_code",
                        lambda *a, **k: pytest.fail("a test tried to reach Google's token endpoint"))
    monkeypatch.setattr(gemini_api, "_post", _no_real_google)


@pytest.fixture(autouse=True)
def isolate_app_log(monkeypatch, tmp_path):
    """No test writes to the real app.log; tests that check the log read this one."""
    monkeypatch.setattr(error_log, "log_path", lambda: tmp_path / "app.log")


@pytest.fixture(autouse=True)
def collect_on_the_main_thread():
    """As in the app: no automatic cycle collection, which could free Tk objects in a worker thread
    and make Tcl panic when that thread ends. Collect here, on the test's (main) thread."""
    was_enabled = gc.isenabled()
    gc.disable()
    yield
    gc.collect()
    if was_enabled:
        gc.enable()
