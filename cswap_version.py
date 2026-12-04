"""Which cswap is installed, whether a newer one is out, and how to update it.

The newest version comes from cswap's own daily update check (its cache file),
so the app normally makes no network request. Only when that cache is missing
or older than STALE_AFTER does the app ask PyPI itself, at most once a day.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

from cswap_actions import CREATE_NEW_CONSOLE
from cswap_data import CREATE_NO_WINDOW, CswapError, find_cswap
from resources import resource_path

MIN_VERSION = "1.4.0"                # plan in the JSON, `cswap login`, and cswap follows the real login
PYPI_URL = "https://pypi.org/pypi/claude-swap/json"
STALE_AFTER_S = 2 * 24 * 3600
OWN_CHECK_EVERY_S = 24 * 3600
VERSION_TIMEOUT_S = 30
PYPI_TIMEOUT_S = 10
UPGRADE_SCRIPT = resource_path("cswap_upgrade.ps1")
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


def _read_cache(path: Path, now: float) -> str | None:
    """Version stored in a {"timestamp": ..., "data": "1.4.0"} cache, if fresh enough."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if now - float(raw["timestamp"]) > STALE_AFTER_S:
            return None
        found = parse_version(str(raw["data"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return ".".join(map(str, found)) if found else None


def cswap_cache_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".claude-swap-backup" / "cache" / "update_check.json"


def own_cache_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXUsageSwap" / "cswap_latest.json"


def _ask_pypi() -> str | None:
    request = urllib.request.Request(PYPI_URL, headers={"User-Agent": "FoX-Usage-Swap update check"})
    try:
        with urllib.request.urlopen(request, timeout=PYPI_TIMEOUT_S) as response:
            found = parse_version(json.loads(response.read().decode("utf-8"))["info"]["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return ".".join(map(str, found)) if found else None


def latest_version(home: Path | None = None, own_cache: Path | None = None, now: float | None = None,
                   ask_pypi=_ask_pypi, force: bool = False) -> str | None:
    """Newest cswap release: cswap's cache, else the app's own (at most one PyPI request a day).

    `force` (the "Check for updates" button) skips both caches and asks PyPI now.
    """
    now = time.time() if now is None else now
    own = own_cache or own_cache_path()
    if force:
        return _store_lookup(own, now, ask_pypi()) or _read_cache(cswap_cache_path(home), now)
    found = _read_cache(cswap_cache_path(home), now)
    if found:
        return found
    try:
        raw = json.loads(own.read_text(encoding="utf-8"))
        if now - float(raw["timestamp"]) < OWN_CHECK_EVERY_S:
            cached = parse_version(str(raw.get("data")))     # None when the last lookup failed
            return ".".join(map(str, cached)) if cached else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return _store_lookup(own, now, ask_pypi())


def _store_lookup(own: Path, now: float, found: str | None) -> str | None:
    """Remember a PyPI lookup (also a failed one, so the next try waits a day)."""
    try:
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_text(json.dumps({"timestamp": now, "data": found}), encoding="utf-8")
    except OSError:
        pass
    return found


def check(force: bool = False) -> tuple[str | None, str | None]:
    """(installed, newest) for the app's version check."""
    return installed_version(), latest_version(force=force)


def upgrade_tool() -> tuple[str, str] | None:
    """('uv' | 'pipx', path) for the tool that installed cswap, None when neither is found."""
    uv = shutil.which("uv") or next((str(p) for p in (Path.home() / ".local" / "bin" / "uv.exe",) if p.exists()), None)
    if uv:
        return "uv", uv
    pipx = shutil.which("pipx")
    return ("pipx", pipx) if pipx else None


def upgrade_command(tool: tuple[str, str], cswap: str) -> list[str]:
    kind, path = tool
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(UPGRADE_SCRIPT),
            "-Tool", kind, "-ToolPath", path, "-Cswap", cswap]


def start_upgrade() -> subprocess.Popen:
    """Console window that updates cswap (`uv tool upgrade claude-swap`)."""
    tool = upgrade_tool()
    if tool is None:
        raise CswapError("Neither uv nor pipx was found. Update cswap the way you installed it.")
    if not UPGRADE_SCRIPT.exists():
        raise CswapError("cswap_upgrade.ps1 is missing from the app folder.")
    try:
        return subprocess.Popen(upgrade_command(tool, find_cswap()), cwd=str(Path.home()),
                                creationflags=CREATE_NEW_CONSOLE)
    except OSError as exc:
        raise CswapError(f"Could not open the update window: {exc}") from exc
