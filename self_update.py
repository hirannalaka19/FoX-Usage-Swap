"""Update the app itself from its GitHub releases.

The newest release is read from the public GitHub API. When its version is
higher than the running one and it carries the app's .exe, the app can
download it, check it against the size and SHA-256 that GitHub reports, and
hand over to a small script that swaps the file once the app has closed and
starts the new version.

Only the packaged .exe can replace itself; a copy run from source is told to
use git instead. A private repository answers "not found", which simply means
"no update".
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cswap_data import CREATE_NO_WINDOW
from cswap_version import is_newer, parse_version
from resources import is_frozen, resource_path

API_TIMEOUT_S = 15
DOWNLOAD_TIMEOUT_S = 60
CHUNK = 256 * 1024
MAX_BYTES = 300 * 1024 * 1024
MIN_BYTES = 1024 * 1024
UPDATE_SCRIPT = "app_update.ps1"
ALLOWED_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")


class UpdateError(Exception):
    """The update could not be downloaded or verified."""


@dataclass(frozen=True)
class Release:
    version: str            # "1.2.0"
    tag: str                # "v1.2.0"
    url: str                # download link of the .exe asset
    size: int
    sha256: str | None      # lower-case hex, when GitHub reports it
    page: str               # release page for people
    notes: str


def api_url(repo: str) -> str:
    return f"https://api.github.com/repos/{repo}/releases/latest"


def parse_release(data: object, asset_name: str) -> Release | None:
    """Pick the app's .exe out of a GitHub "latest release" answer."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "")
    version = parse_version(tag)
    assets = data.get("assets") if isinstance(data.get("assets"), list) else []
    asset = next((a for a in assets if isinstance(a, dict) and a.get("name") == asset_name), None)
    if version is None or asset is None:
        return None
    url, size = str(asset.get("browser_download_url") or ""), asset.get("size")
    if not url.startswith("https://") or not isinstance(size, int):
        return None
    digest = str(asset.get("digest") or "")
    sha256 = digest[7:].lower() if digest.lower().startswith("sha256:") and len(digest) == 71 else None
    return Release(".".join(map(str, version)), tag, url, size, sha256,
                   str(data.get("html_url") or ""), str(data.get("body") or "")[:2000])


RELEASE_URL = re.compile(r"^https://github\.com/([A-Za-z0-9-]+)/[A-Za-z0-9._-]+/releases/download/[^?#]+$")


def from_owner(release: Release, repo: str) -> bool:
    """The .exe is a release download from the same GitHub account as `repo` ("owner/name").

    Only the owner is compared: GitHub keeps answering under the old name after a repository is
    renamed, but the download links it returns carry the new name.
    """
    match = RELEASE_URL.match(release.url)
    return match is not None and match.group(1).lower() == repo.partition("/")[0].lower()


def fetch_latest(repo: str, asset_name: str, opener: Callable = urllib.request.urlopen) -> Release | None:
    """Newest published release with the app's .exe, or None (also for a private or empty repo)."""
    request = urllib.request.Request(api_url(repo), headers={
        "Accept": "application/vnd.github+json", "User-Agent": "FoX-Usage-Swap update check"})
    try:
        with opener(request, timeout=API_TIMEOUT_S) as response:
            release = parse_release(json.loads(response.read().decode("utf-8")), asset_name)
    except (OSError, ValueError):       # URLError and HTTPError are OSError
        return None
    return release if release is not None and from_owner(release, repo) else None


def is_update(release: Release | None, current: str) -> bool:
    return release is not None and is_newer(release.version, current)


def update_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXUsageSwap" / "update"


def _host_allowed(url: str) -> bool:
    parts = urllib.request.urlparse(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


class _GitHubOnly(urllib.request.HTTPRedirectHandler):
    """GitHub redirects a release download to its file servers; follow it nowhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _host_allowed(newurl):
            raise urllib.error.URLError("the download was redirected away from GitHub")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_download(request: urllib.request.Request, timeout: float):
    return urllib.request.build_opener(_GitHubOnly).open(request, timeout=timeout)


def download(release: Release, folder: Path | None = None, opener: Callable = open_download,
             progress: Callable[[int, int], None] | None = None) -> Path:
    """Download the release's .exe and verify it. Returns the downloaded file."""
    if not _host_allowed(release.url):
        raise UpdateError("The download link does not point at GitHub.")
    if not release.sha256:
        raise UpdateError("GitHub reports no checksum for this release, so it was not installed. "
                          "You can download it from the release page instead.")
    if not MIN_BYTES <= release.size <= MAX_BYTES:
        raise UpdateError("The release file has an unexpected size.")
    folder = folder or update_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"FoXUsageSwap-{release.version}.exe"
    partial = target.with_suffix(".part")
    request = urllib.request.Request(release.url, headers={"User-Agent": "FoX-Usage-Swap updater"})
    digest, done = hashlib.sha256(), 0
    try:
        with opener(request, timeout=DOWNLOAD_TIMEOUT_S) as response, partial.open("wb") as out:
            final_url = getattr(response, "geturl", lambda: release.url)()
            if not _host_allowed(final_url):
                raise UpdateError("The download was redirected away from GitHub.")
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                done += len(chunk)
                if done > release.size:
                    raise UpdateError("The download is larger than GitHub said it would be.")
                digest.update(chunk)
                out.write(chunk)
                if progress:
                    progress(done, release.size)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"The download failed: {exc}") from exc
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    if done != release.size:
        partial.unlink(missing_ok=True)
        raise UpdateError("The download was cut short.")
    if digest.hexdigest() != release.sha256:
        partial.unlink(missing_ok=True)
        raise UpdateError("The downloaded file does not match the checksum on GitHub.")
    os.replace(partial, target)
    return target


def can_self_update() -> bool:
    """Only the packaged .exe can swap itself."""
    return is_frozen()


def swap_command(new_exe: Path, target_exe: Path, script: Path, pid: int, sha256: str) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", str(script), "-ProcessId", str(int(pid)), "-Source", str(new_exe), "-Target", str(target_exe),
            "-Sha256", sha256]


def start_swap(new_exe: Path, target_exe: Path | None = None, pid: int | None = None,
               sha256: str | None = None) -> subprocess.Popen:
    """Start the script that replaces the running .exe after this process exits, then relaunches it.

    The script checks the file against `sha256` once more right before it swaps.
    """
    if not sha256 or len(sha256) != 64 or not all(c in "0123456789abcdef" for c in sha256):
        raise UpdateError("The update has no valid checksum, so it was not installed.")
    target_exe = target_exe or Path(sys.executable)
    script = update_dir() / UPDATE_SCRIPT
    try:
        script.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resource_path(UPDATE_SCRIPT), script)   # the bundled copy vanishes when the app exits
        return subprocess.Popen(swap_command(new_exe, target_exe, script, pid or os.getpid(), sha256),
                                cwd=str(Path.home()), creationflags=CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise UpdateError(f"Could not start the updater: {exc}") from exc
