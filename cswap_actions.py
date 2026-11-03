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

CREATE_NEW_CONSOLE = 0x00000010
SWITCH_TIMEOUT_S = 60
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_VERSION_RE = re.compile(r"anthropic\.claude-code-(\d+(?:\.\d+)*)")
SCRIPT_DIR = Path(__file__).resolve().parent
LOGIN_SCRIPT = SCRIPT_DIR / "account_login.ps1"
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
    claude: str, cswap: str, *, mode: str, email: str | None = None,
    alias: str | None = None, restore_number: int | None = None,
) -> list[str]:
    if mode not in ("relogin", "add"):
        raise CswapError(f"Unknown sign-in mode: {mode}")
    if email is not None and not EMAIL_RE.match(email):
        raise CswapError(f"Not a valid email address: {email!r}")
    cmd = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", str(LOGIN_SCRIPT), "-Claude", claude, "-Cswap", cswap, "-Mode", mode,
    ]
    if email:
        cmd += ["-Email", email]
    if alias:
        try:
            cmd += ["-Alias", normalize_alias(alias)]
        except ValueError as exc:
            raise CswapError(str(exc)) from exc
    if restore_number:
        cmd += ["-RestoreNumber", str(int(restore_number))]
    return cmd


def _open_console(cmd: list[str]) -> subprocess.Popen:
    if not LOGIN_SCRIPT.exists():
        raise CswapError("account_login.ps1 is missing from the app folder.")
    try:
        return subprocess.Popen(cmd, cwd=str(SCRIPT_DIR), creationflags=CREATE_NEW_CONSOLE)
    except OSError as exc:
        raise CswapError(f"Could not open the sign-in window: {exc}") from exc


def _require_claude() -> str:
    claude = find_claude()
    if not claude:
        raise CswapError("Claude Code was not found. Install it or add 'claude' to PATH.")
    return claude


def start_relogin(account: Account, active_number: int | None) -> subprocess.Popen:
    """Console window that signs this account in again and saves it."""
    restore = None if account.active or active_number == account.number else active_number
    cmd = build_login_command(_require_claude(), find_cswap(), mode="relogin",
                              email=account.email, restore_number=restore)
    return _open_console(cmd)


def start_add_account(alias: str | None, active_number: int | None) -> subprocess.Popen:
    """Console window that signs in a new account and adds it to cswap."""
    cmd = build_login_command(_require_claude(), find_cswap(), mode="add",
                              alias=alias or None, restore_number=active_number)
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
        return SwitchResult(ok=False, message="cswap remove took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    output = "\n".join((proc.stdout, proc.stderr))
    if proc.returncode == 0 and "Removed" in output:
        return SwitchResult(ok=True, message=f"Removed account #{int(number)}")
    if "Cancelled" in output:
        return SwitchResult(ok=False, message="cswap cancelled the removal.")
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    return SwitchResult(ok=False, message=lines[-1] if lines else "cswap remove failed")


def set_alias(number: int, alias: str | None) -> SwitchResult:
    """Rename (or clear, when alias is empty) an account's alias."""
    try:
        args = ["alias", str(int(number))]
        args += [normalize_alias(alias)] if alias else ["--unset"]
        proc = _run_cswap(args)
    except ValueError as exc:
        return SwitchResult(ok=False, message=str(exc))
    except subprocess.TimeoutExpired:
        return SwitchResult(ok=False, message="cswap alias took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    if proc.returncode == 0:
        return SwitchResult(ok=True, message=f"Renamed to {normalize_alias(alias)}" if alias else "Alias removed")
    detail = (proc.stderr or proc.stdout).strip().splitlines()
    return SwitchResult(ok=False, message=detail[-1] if detail else "cswap alias failed")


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
        return SwitchResult(ok=False, message="cswap switch took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    result = parse_switch_output(proc.stdout, proc.returncode)
    if not result.ok and proc.stderr.strip():
        return SwitchResult(ok=False, message=proc.stderr.strip().splitlines()[-1])
    return result
