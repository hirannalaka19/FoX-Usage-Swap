"""Which cswap is installed, and whether it is new enough for this app.

Only the local `cswap --version` is read; the app never looks for or installs
cswap updates. When cswap is older than MIN_VERSION the app says so and how to
update it yourself (`uv tool upgrade claude-swap`).
"""

from __future__ import annotations

import os
import re
import subprocess

from cswap_data import CREATE_NO_WINDOW, TOOL_NAME, CswapError, find_cswap

MIN_VERSION = "1.4.0"                # plan in the JSON, `cswap login`, and cswap follows the real login
UPGRADE_HINT = f"uv tool upgrade {TOOL_NAME}"
VERSION_TIMEOUT_S = 30
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    match = _VERSION.search(text or "")
    return tuple(int(p) for p in match.groups()) if match else None


def is_newer(candidate: str | None, current: str | None) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


def older_than(current: str | None, minimum: str) -> bool:
    a, b = parse_version(current), parse_version(minimum)
    return a is not None and b is not None and a < b


def installed_version() -> str | None:
    """`cswap --version` -> '1.4.0' (None when cswap cannot be run)."""
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run([find_cswap(), "--version"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=VERSION_TIMEOUT_S,
                              creationflags=flags)
    except (OSError, subprocess.TimeoutExpired, CswapError):
        return None
    found = parse_version(proc.stdout or proc.stderr)
    return ".".join(map(str, found)) if found else None
