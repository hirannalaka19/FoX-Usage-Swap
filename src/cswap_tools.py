"""More cswap actions: per-account settings, a terminal as one account, auto-switch.

Everything goes through the cswap command line, so cswap stays the single
owner of its own files.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from cswap_actions import CREATE_NEW_CONSOLE, SwitchResult, _run_cswap, find_claude
from cswap_data import CREATE_NO_WINDOW, Account, CswapError, find_cswap

PRIORITY_MIN, PRIORITY_MAX = 0, 1000
THRESHOLD_MIN, THRESHOLD_MAX = 40.0, 99.9   # cswap 1.3 lowered the floor to 40
AUTO_STOP_TIMEOUT_S = 5
QUOTE = chr(34)
TASKLIST_TIMEOUT_S = 20


def parse_priority(text: str) -> int:
    """Whole number 0-1000; raises ValueError with a readable reason."""
    try:
        value = int(text.strip())
    except ValueError:
        raise ValueError("Enter a whole number.") from None
    if not PRIORITY_MIN <= value <= PRIORITY_MAX:
        raise ValueError(f"Use a number from {PRIORITY_MIN} to {PRIORITY_MAX}.")
    return value


def parse_threshold(text: str) -> float:
    """Percent 50-99.9 (a trailing % is fine); raises ValueError with a readable reason."""
    try:
        value = float(text.strip().rstrip("%").strip())
    except ValueError:
        raise ValueError("Enter a percentage, for example 85.") from None
    if not THRESHOLD_MIN <= value <= THRESHOLD_MAX:
        raise ValueError(f"Use a value from {THRESHOLD_MIN:.0f} to {THRESHOLD_MAX}.")
    return round(value, 1)


def _result(args: list[str], success: str) -> SwitchResult:
    try:
        proc = _run_cswap(args)
    except subprocess.TimeoutExpired:
        return SwitchResult(ok=False, message="cswap took too long.")
    except (OSError, CswapError) as exc:
        return SwitchResult(ok=False, message=str(exc))
    if proc.returncode == 0:
        return SwitchResult(ok=True, message=success)
    lines = [ln.strip() for ln in (proc.stderr or proc.stdout).splitlines() if ln.strip()]
    return SwitchResult(ok=False, message=lines[-1] if lines else "cswap refused the change.")


def set_priority(number: int, priority: int | None) -> SwitchResult:
    """Set the auto-switch priority; None returns it to 0."""
    if priority is None:
        return _result(["priority", str(int(number)), "--unset"], "Priority reset to 0")
    return _result(["priority", str(int(number)), str(int(priority))], f"Priority set to {int(priority)}")


def set_threshold(number: int, percent: float | None) -> SwitchResult:
    """Set this account's switch-away point; None returns it to the global default."""
    if percent is None:
        return _result(["threshold", str(int(number)), "--unset"], "Using the app's switch-away level again")
    return _result(["threshold", str(int(number)), f"{percent:g}"], f"Switch-away point set to {percent:g}%")


def set_paused(number: int, paused: bool) -> SwitchResult:
    """Hold an account out of (or return it to) cswap's automatic rotation."""
    command = "disable" if paused else "enable"
    done = "Paused: auto-switch will skip it" if paused else "Back in the auto-switch rotation"
    return _result([command, str(int(number))], done)


def map_folder(number: int, folder: str) -> SwitchResult:
    """`cswap map N PATH`: Claude Code started in that folder with `cswap run` uses this account."""
    return _result(["map", str(int(number)), folder], f"Mapped {Path(folder).name or folder}")


def unmap_folder(folder: str) -> SwitchResult:
    return _result(["unmap", folder], f"Removed the mapping for {Path(folder).name or folder}")


def export_accounts(destination: str) -> SwitchResult:
    """`cswap export PATH`: every account's login in one JSON file (plain text, keep it private)."""
    return _result(["export", destination], f"Backup saved to {Path(destination).name}")


def import_accounts(source: str) -> SwitchResult:
    """`cswap import PATH`: add the accounts from a backup; existing ones are left as they are."""
    return _result(["import", source], f"Accounts restored from {Path(source).name}")


def terminal_command(account: Account, cswap: str) -> list[str]:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in account.name)
    return ["cmd.exe", "/k", "title", f"Claude-as-{safe}", "&", cswap, "run", str(int(account.number))]


def terminal_env(claude: str | None, base: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for the new terminal with Claude Code's folder on PATH."""
    env = dict(base if base is not None else os.environ)
    if claude:
        folder = str(Path(claude).parent)
        parts = env.get("PATH", "").split(os.pathsep)
        if folder not in parts:
            env["PATH"] = os.pathsep.join([folder, *parts])
    return env


def open_terminal_as(account: Account, cwd: Path | None = None) -> subprocess.Popen:
    """New console running Claude Code as this account only (`cswap run`)."""
    try:
        return subprocess.Popen(
            terminal_command(account, find_cswap()), cwd=str(cwd or Path.home()),
            env=terminal_env(find_claude()), creationflags=CREATE_NEW_CONSOLE,
        )
    except OSError as exc:
        raise CswapError(f"Could not open a terminal: {exc}") from exc


class AutoSwitcher:
    """Runs `cswap auto` hidden while enabled; cswap decides when to switch.

    The process id is written to `pid_file`, so a copy left behind by a crashed
    or force-closed app is stopped before a new one starts.
    """

    def __init__(self, pid_file: Path | None = None) -> None:
        self._proc: subprocess.Popen | None = None
        self.pid_file = pid_file

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self.running:
            return
        self.stop_stale()
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self._proc = subprocess.Popen(
                [find_cswap(), "auto"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=flags,
            )
        except OSError as exc:
            self._proc = None
            raise CswapError(f"Could not start auto-switch: {exc}") from exc
        self._write_pid(self._proc.pid)

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            kill_tree(proc.pid)
        self._write_pid(None)

    def stop_stale(self) -> bool:
        """Stop a `cswap auto` left running by an earlier app session. True if one was found."""
        pid = self._read_pid()
        if pid is None:
            return False
        self._write_pid(None)
        if "cswap" not in process_name(pid).lower():
            return False        # that id now belongs to some other program: leave it alone
        kill_tree(pid)
        return True

    def _read_pid(self) -> int | None:
        try:
            return int(self.pid_file.read_text(encoding="utf-8").strip()) if self.pid_file else None
        except (OSError, ValueError):
            return None

    def _write_pid(self, pid: int | None) -> None:
        if self.pid_file is None:
            return
        try:
            if pid is None:
                self.pid_file.unlink(missing_ok=True)
            else:
                self.pid_file.parent.mkdir(parents=True, exist_ok=True)
                self.pid_file.write_text(str(pid), encoding="utf-8")
        except OSError:
            pass


def parse_tasklist_name(output: str) -> str:
    """Image name from one `tasklist /FO CSV /NH` row ('' for 'no tasks' or junk)."""
    first = output.strip().splitlines()[0] if output.strip() else ""
    return first.split(",")[0].strip(QUOTE) if first.startswith(QUOTE) else ""


def process_name(pid: int) -> str:
    """Image name of a running process ('' when it is gone or cannot be read)."""
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=TASKLIST_TIMEOUT_S,
                             creationflags=flags).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return parse_tasklist_name(out)


def kill_tree(pid: int) -> None:
    """Stop a process and its children (cswap.exe is a launcher with Python children)."""
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True,
                       timeout=AUTO_STOP_TIMEOUT_S, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired):
        pass
