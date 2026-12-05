"""Shared test setup.

No test may reach the real `cswap`: a real switch, sign-in or removal changes
the account Claude Code is using on the machine running the tests. Every call
to cswap goes through `find_cswap`, so it is closed off here for all tests; a
test that needs a path patches `find_cswap` itself.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import cswap_actions  # noqa: E402
import cswap_data  # noqa: E402
import cswap_tools  # noqa: E402
import cswap_version  # noqa: E402

CSWAP_USERS = (cswap_data, cswap_actions, cswap_tools, cswap_version)


def _no_real_cswap() -> str:
    raise cswap_data.CswapError("Tests must not run the real cswap.")


@pytest.fixture(autouse=True)
def block_real_cswap(monkeypatch):
    for module in CSWAP_USERS:
        monkeypatch.setattr(module, "find_cswap", _no_real_cswap)
