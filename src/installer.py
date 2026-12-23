"""Install and uninstall for the current user (no admin rights needed).

`FoXUsageSwap.exe --install` copies the app to the user's Programs folder,
creates Desktop and Start Menu shortcuts, and adds an entry to Windows'
"Installed apps" list. `--uninstall` (what that entry runs) removes them again.
It also registers the app id and the `foxusageswap://` link type that notification
buttons use.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from cswap_data import CREATE_NO_WINDOW
from toasts import APP_ID, PROTOCOL

TITLE = "FoX Usage Swap"
EXE_NAME = "FoXUsageSwap.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FoXUsageSwap"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "FoXUsageSwap"
APP_ID_KEY = rf"Software\Classes\AppUserModelId\{APP_ID}"
PROTOCOL_KEY = rf"Software\Classes\{PROTOCOL}"
PUBLISHER = "FoX"

SHORTCUT_SCRIPT = """
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $path = Join-Path $folder ($env:FOX_TITLE + '.lnk')
    if ($env:FOX_REMOVE -eq '1') { Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue; continue }
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $env:FOX_TARGET
    $link.WorkingDirectory = Split-Path $env:FOX_TARGET
    $link.IconLocation = $env:FOX_TARGET
    $link.Description = 'Claude and Gemini account limits, and switching between accounts'
    $link.Save()
}
"""


def install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / TITLE


def installed_exe() -> Path:
    return install_dir() / EXE_NAME


def is_installed_copy(exe: Path) -> bool:
    """True when `exe` is the installed app (not a download or a build folder)."""
    try:
        return exe.resolve() == installed_exe().resolve()
    except OSError:
        return False


def uninstall_values(exe: Path, version: str) -> dict[str, object]:
    """What Windows shows for the app in "Installed apps"."""
    return {
        "DisplayName": TITLE,
        "DisplayVersion": version,
        "Publisher": PUBLISHER,
        "DisplayIcon": str(exe),
        "InstallLocation": str(exe.parent),
        "UninstallString": subprocess.list2cmdline([str(exe), "--uninstall"]),
        "NoModify": 1,
        "NoRepair": 1,
    }


def _write_key(path: str, values: dict[str, object]) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        for name, value in values.items():
            kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
            winreg.SetValueEx(key, name, 0, kind, value)


def _subkeys(path: str) -> list[str]:
    import winreg
    names: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            while True:
                names.append(winreg.EnumKey(key, len(names)))
    except OSError:            # no more subkeys, or no such key
        pass
    return names


def _delete_tree(path: str) -> None:
    import winreg
    for name in _subkeys(path):
        _delete_tree(path + "\\" + name)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        pass


def link_command(command: list[str]) -> str:
    """Command line Windows runs for a foxusageswap:// link. The link is one quoted argument."""
    return subprocess.list2cmdline(command) + ' "%1"'


def shell_registered() -> bool:
    """The app id and the link type are already in the registry."""
    try:
        import winreg
        for path in (APP_ID_KEY, PROTOCOL_KEY + r"\shell\open\command"):
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, path))
    except (OSError, ImportError):
        return False
    return True


def should_register_shell(exe: Path, frozen: bool) -> bool:
    """The installed copy keeps the registration pointing at itself; other copies only fill a gap."""
    return (frozen and is_installed_copy(exe)) or not shell_registered()


def register_shell(command: list[str], icon: Path | None) -> bool:
    """Register the app id (for notifications) and the foxusageswap:// link type. Safe to repeat."""
    try:
        app_values: dict[str, object] = {"DisplayName": TITLE}
        if icon is not None and icon.exists():
            app_values["IconUri"] = str(icon)
        _write_key(APP_ID_KEY, app_values)
        _write_key(PROTOCOL_KEY, {"": f"URL:{TITLE}", "URL Protocol": ""})
        _write_key(PROTOCOL_KEY + r"\shell\open\command", {"": link_command(command)})
    except (OSError, ImportError):
        return False
    return True


def notification_icon(source: Path, folder: Path | None = None) -> Path | None:
    """A lasting copy of the logo for notifications (the packaged one lives in a temp folder)."""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    target = (folder or Path(base) / "FoXUsageSwap") / "icon.png"
    try:
        if not target.exists() or target.stat().st_size != source.stat().st_size:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    except OSError:
        return None
    return target


def _shortcuts(target: Path | None) -> bool:
    env = {**os.environ, "FOX_TITLE": TITLE, "FOX_TARGET": str(target or ""), "FOX_REMOVE": "0" if target else "1"}
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", SHORTCUT_SCRIPT], env=env,
                                capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def install(source: Path, version: str) -> Path:
    """Copy `source` into place, add shortcuts and the Installed-apps entry. Returns the installed exe.

    Raises PermissionError when the installed copy is running and cannot be replaced.
    """
    target = installed_exe()
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != target.resolve():
        shutil.copy2(source, target)
    _write_key(UNINSTALL_KEY, uninstall_values(target, version))
    register_shell([str(target)], None)
    _shortcuts(target)
    return target


CLEANUP_SCRIPT = """
try { Wait-Process -Id ([int]$env:FOX_PID) -Timeout 600 -ErrorAction SilentlyContinue } catch {}
foreach ($folder in ($env:FOX_FOLDERS -split '\\|')) {
    for ($try = 0; $try -lt 60 -and $folder -and (Test-Path -LiteralPath $folder); $try++) {
        try { Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction Stop }
        catch { Start-Sleep -Milliseconds 500 }
    }
}
"""


def cleanup_env(folders: list[Path], pid: int, base: dict[str, str] | None = None) -> dict[str, str]:
    """Folders and process id for CLEANUP_SCRIPT, handed over as data, never as command text."""
    return {**(os.environ if base is None else base), "FOX_PID": str(int(pid)),
            "FOX_FOLDERS": "|".join(str(folder) for folder in folders)}


def data_folders() -> list[Path]:
    """Everything the app keeps: settings and history, and the Gemini accounts with their logins."""
    base = Path(os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"))
    return [base / "FoXUsageSwap", base / "FoX Usage Swap"]


def uninstall(purge_data: bool = False) -> None:
    """Remove shortcuts and registry entries, then delete the install folder once this process exits."""
    _shortcuts(None)
    for key in (UNINSTALL_KEY, APP_ID_KEY, PROTOCOL_KEY):
        _delete_tree(key)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_VALUE)
    except (OSError, ImportError):
        pass
    folders = [install_dir(), *(data_folders() if purge_data else ())]
    # The exe cannot delete itself while running: a hidden helper waits for this process to end.
    present = [folder for folder in folders if folder.exists()]
    if present:
        try:
            subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                              "-Command", CLEANUP_SCRIPT], env=cleanup_env(present, os.getpid()),
                             cwd=str(Path.home()), creationflags=CREATE_NO_WINDOW,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def message_box(text: str, title: str = TITLE) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    except (AttributeError, OSError):
        pass


def ask_yes_no(text: str, title: str = TITLE) -> bool:
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, title, 0x24) == 6      # question icon, Yes = 6
    except (AttributeError, OSError):
        return False


def portable_marker() -> Path:
    """Exists once the user chose to run a downloaded copy without installing it."""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXUsageSwap" / "portable.flag"


def should_offer_install(exe: Path, frozen: bool, marker: Path | None = None) -> bool:
    """A packaged copy started from somewhere else (a download) offers to install itself once."""
    marker = marker or portable_marker()
    return frozen and not is_installed_copy(exe) and not marker.exists()


def offer_install(exe: Path, version: str, ask: Callable[[str], bool] = ask_yes_no) -> bool:
    """Ask, install and start the installed copy. True when the caller should exit."""
    question = (f"Install {TITLE} {version}?\n\nYes: copies it to your Programs folder, adds Desktop and Start Menu "
                "shortcuts and an entry under Installed apps.\nNo: runs it from here without installing.")
    if not ask(question):
        try:
            marker = portable_marker()
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("portable", encoding="utf-8")
        except OSError:
            pass
        return False
    try:
        target = install(exe, version)
    except PermissionError:
        message_box(f"{TITLE} is running. Quit it from the tray icon (right-click the fox, Quit) and try again.")
        return True
    except OSError as exc:
        message_box(f"Could not install: {exc}")
        return False
    try:
        subprocess.Popen([str(target)], cwd=str(target.parent))
    except OSError:
        message_box(f"Installed. Start it from the Start Menu: {TITLE}")
    return True
