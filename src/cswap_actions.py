"""Actions the app can take: switch, rename alias, re-login, add account."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from cswap_data import CREATE_NO_WINDOW, Account, CswapError, find_cswap
from resources import resource_path

CREATE_NEW_CONSOLE = 0x00000010
SWITCH_TIMEOUT_S = 60
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_VERSION_RE = re.compile(r"anthropic\.claude-code-(\d+(?:\.\d+)*)")
LOGIN_SCRIPT = resource_path("account_login.ps1")
ALIAS_RE = re.compile(r"^[a-z0-9_.-]+$")
MAX_ALIAS_LEN = 32


@dataclass(frozen=True)
class SwitchResult:
    ok: bool
    message: str


def _version_key(path: Path) -> tuple[int, ...]:
    match = _VERSION_RE.search(str(path))
    return tuple(int(p) for p in match.group(1).split(".")) if match else ()


def find_claude(home: Path | None = None) -> str | None:
    """Claude Code CLI: PATH first, then common install spots, then VS Code."""
    found = shutil.which("claude")
    if found:
        return found
    home = home or Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    for candidate in (
        home / ".local" / "bin" / "claude.exe",
        appdata / "npm" / "claude.cmd",
        home / "AppData" / "Local" / "Programs" / "claude" / "claude.exe",
    ):
        if candidate.exists():
            return str(candidate)
    bundled = sorted(
        (home / ".vscode" / "extensions").glob(
            "anthropic.claude-code-*/resources/native-binary/claude.exe"
        ),
        key=_version_key,
    )
    return str(bundled[-1]) if bundled else None


def normalize_alias(name: str) -> str:
    """Same rules cswap enforces; raises ValueError with a readable reason."""
    alias = name.strip().lower()
    if not alias:
        raise ValueError("Alias cannot be empty.")
    if len(alias) > MAX_ALIAS_LEN:
        raise ValueError(f"Keep it to {MAX_ALIAS_LEN} characters or fewer.")
    if alias.isdigit():
        raise ValueError("Alias cannot be only numbers.")
    if alias.startswith("-"):
        raise ValueError("Alias cannot start with '-'.")
    if not ALIAS_RE.match(alias):
        raise ValueError("Use only letters, digits, '-', '_' and '.'.")
    return alias


def build_login_command(
    cswap: str, claude: str | None, *, number: int | None = None, label: str | None = None,
    alias: str | None = None, browser: bool = False,
) -> list[str]:
    """Console command for `cswap login` (renew slot `number`, or add a new account).

    `claude` is Claude Code's executable: its folder goes on PATH so cswap can
    run `claude auth login` even when Claude Code is only inside VS Code.
    """
    cmd = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", str(LOGIN_SCRIPT), "-Cswap", cswap,
    ]
    if claude:
        cmd += ["-ClaudeDir", str(Path(claude).parent)]
    if number is not None:
        if int(number) <= 0:
            raise CswapError(f"Not a valid account slot: {number!r}")
        cmd += ["-Number", str(int(number))]
    if label:
        cmd += ["-Label", "".join(ch for ch in label if ch.isalnum() or ch in "._@- ")[:60]]
    if alias:
        try:
            cmd += ["-Alias", normalize_alias(alias)]
        except ValueError as exc:
            raise CswapError(str(exc)) from exc
    if browser:
        cmd.append("-Browser")
    return cmd


def _open_console(cmd: list[str]) -> subprocess.Popen:
    if not LOGIN_SCRIPT.exists():
        raise CswapError("account_login.ps1 is missing from the app folder.")
    try:
        return subprocess.Popen(cmd, cwd=str(Path.home()), creationflags=CREATE_NEW_CONSOLE)
    except OSError as exc:
        raise CswapError(f"Could not open the sign-in window: {exc}") from exc


def _require_claude() -> str:
    claude = find_claude()
    if not claude:
        raise CswapError("Claude Code was not found. Install it or add 'claude' to PATH.")
    return claude


def start_relogin(account: Account, browser: bool = False) -> subprocess.Popen:
    """Console window that renews this account's stored login (`cswap login N`).

    The account Claude Code is using stays signed in; nothing is switched.
    `browser` opens the default browser instead of printing a link to paste a code from.
    """
    cmd = build_login_command(find_cswap(), _require_claude(), number=account.number, label=account.name,
                              browser=browser)
    return _open_console(cmd)


def start_add_account(alias: str | None, browser: bool = False) -> subprocess.Popen:
    """Console window that signs in a new account and adds it (`cswap login`)."""
    cmd = build_login_command(find_cswap(), _require_claude(), alias=alias or None, browser=browser)
    return _open_console(cmd)


def _run_cswap(args: list[str], answer: str | None = None) -> subprocess.CompletedProcess:
    """Run cswap hidden. `answer` is fed to its prompt; otherwise stdin is closed."""
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    stdin = {"input": answer} if answer is not None else {"stdin": subprocess.DEVNULL}
    return subprocess.run(
        [find_cswap(), *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=SWITCH_TIMEOUT_S, creationflags=flags, **stdin,
    )


CONFIRM_YES = "y\n"


def remove_account(number: int) -> SwitchResult:
    """`cswap remove N`, answering its 'are you sure' prompt with yes.

    The app asks the user first; cswap has no --yes flag, so the confirmation is
    passed on stdin (the same thing cswap's own dashboard does internally).
    """
    try:
        proc = _run_cswap(["remove", str(int(number))], answer=CONFIRM_YES)
    except subprocess.TimeoutExpired:
        return SwitchResult(ok=False, message="Removing the account took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    output = "\n".join((proc.stdout, proc.stderr))
    if proc.returncode == 0 and "Removed" in output:
        return SwitchResult(ok=True, message=f"Removed account #{int(number)}")
    if "Cancelled" in output:
        return SwitchResult(ok=False, message="The removal was cancelled.")
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    return SwitchResult(ok=False, message=lines[-1] if lines else "The account could not be removed")


def set_alias(number: int, alias: str | None) -> SwitchResult:
    """Rename (or clear, when alias is empty) an account's alias."""
    try:
        args = ["alias", str(int(number))]
        args += [normalize_alias(alias)] if alias else ["--unset"]
        proc = _run_cswap(args)
    except ValueError as exc:
        return SwitchResult(ok=False, message=str(exc))
    except subprocess.TimeoutExpired:
        return SwitchResult(ok=False, message="Renaming took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    if proc.returncode == 0:
        return SwitchResult(ok=True, message=f"Renamed to {normalize_alias(alias)}" if alias else "Alias removed")
    detail = (proc.stderr or proc.stdout).strip().splitlines()
    return SwitchResult(ok=False, message=detail[-1] if detail else "The account could not be renamed")


def parse_switch_output(stdout: str, returncode: int) -> SwitchResult:
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        ok = bool(data.get("switched")) and returncode == 0
        message = str(data.get("message") or ("Switched" if ok else "Switch failed"))
        return SwitchResult(ok=ok, message=message)
    tail = stdout.strip().splitlines()
    return SwitchResult(ok=returncode == 0, message=tail[-1] if tail else "Switch finished")


def switch_account(number: int) -> SwitchResult:
    try:
        proc = _run_cswap(["switch", str(int(number)), "--json"])
    except subprocess.TimeoutExpired:
        return SwitchResult(ok=False, message="The switch took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    result = parse_switch_output(proc.stdout, proc.returncode)
    if not result.ok and proc.stderr.strip():
        return SwitchResult(ok=False, message=proc.stderr.strip().splitlines()[-1])
    return result
