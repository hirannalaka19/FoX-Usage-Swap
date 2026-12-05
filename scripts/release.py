"""Publish a new version: bump src/version.py, commit, tag and push.

    python scripts/release.py 1.2.0             bump, test, commit, tag v1.2.0, push
    python scripts/release.py 1.2.0 --dry-run   show what would happen, change nothing

Pushing the tag starts .github/workflows/release.yml, which builds
FoXUsageSwap.exe and publishes it as a GitHub release. Installed copies of the
app look at the newest release once a day and offer to update themselves.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "src" / "version.py"
VERSION_LINE = re.compile(r'^APP_VERSION = "(\d+\.\d+\.\d+)"$', re.MULTILINE)
VERSION_ARG = re.compile(r"^\d+\.\d+\.\d+$")


class ReleaseError(Exception):
    """The release cannot go ahead; the message says why."""


def say(message: str) -> None:
    sys.stdout.write(message + "\n")


def as_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def current_version(text: str) -> str:
    match = VERSION_LINE.search(text)
    if match is None:
        raise ReleaseError("version.py has no APP_VERSION line.")
    return match.group(1)


def with_version(text: str, version: str) -> str:
    return VERSION_LINE.sub(f'APP_VERSION = "{version}"', text, count=1)


def check_version(new: str, current: str) -> None:
    if not VERSION_ARG.match(new):
        raise ReleaseError(f"'{new}' is not a version like 1.2.0.")
    if as_tuple(new) < as_tuple(current):
        raise ReleaseError(f"{new} is older than the current version {current}.")


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def check_repo(tag: str) -> None:
    if git("status", "--porcelain"):
        raise ReleaseError("There are uncommitted changes. Commit them first.")
    if git("tag", "--list", tag):
        raise ReleaseError(f"The tag {tag} already exists here. If its push failed, run: git push origin HEAD {tag}")
    if git("ls-remote", "--tags", "origin", f"refs/tags/{tag}"):
        raise ReleaseError(f"The tag {tag} already exists on GitHub.")


def run_tests() -> None:
    for command in (["-m", "pyflakes", "."], ["-m", "pytest", "-q", "tests"]):
        if subprocess.run([sys.executable, *command], cwd=ROOT).returncode != 0:
            raise ReleaseError(f"python {' '.join(command)} failed. Nothing was released.")


def release(version: str, dry_run: bool) -> None:
    text = VERSION_FILE.read_text(encoding="utf-8")
    current, tag = current_version(text), f"v{version}"
    check_version(version, current)
    check_repo(tag)
    if dry_run:
        say(f"Would release {version} (now {current}): run the tests, update version.py, commit, tag {tag}, push.")
        return
    run_tests()
    if version != current:
        VERSION_FILE.write_text(with_version(text, version), encoding="utf-8", newline="\n")
        git("commit", "-m", f"chore: release {version}", "--", "src/version.py")
    git("tag", "-a", tag, "-m", f"FoX Usage Swap {version}")
    git("push", "origin", "HEAD", tag)
    say(f"Pushed {tag}. GitHub is building the release now; see the repository's Actions tab.")


def main(argv: list[str]) -> int:
    versions = [arg for arg in argv if not arg.startswith("--")]
    if len(versions) != 1:
        say(__doc__ or "")
        return 2
    try:
        release(versions[0], dry_run="--dry-run" in argv)
    except ReleaseError as exc:
        say(f"Not released: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
