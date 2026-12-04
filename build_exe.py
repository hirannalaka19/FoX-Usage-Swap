"""Build dist/FoXUsageSwap.exe: one file, no console, no Python needed to run it.

    python build_exe.py              build only
    python build_exe.py --install    build, copy to your user Programs folder, create
                                     Desktop + Start Menu shortcuts and the
                                     "Installed apps" entry

Needs PyInstaller (pip install -r requirements-dev.txt). The logo, icon, fonts
and helper scripts are bundled inside the .exe. Quit the running app before
--install, or Windows will not let the .exe be replaced.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import installer
from version import APP_VERSION

ROOT = Path(__file__).resolve().parent
NAME = "FoXUsageSwap"
TITLE = "FoX Usage Swap"
DATA_FILES = ("fox_cswap.png", "fox_cswap.ico", "account_login.ps1", "cswap_upgrade.ps1", "app_update.ps1")
DATA_FOLDERS = ("fonts",)
HIDDEN_IMPORTS = ("pystray._win32", "PIL._tkinter_finder")


def log(message: str) -> None:
    sys.stdout.write(message + "\n")


def build_command() -> list[str]:
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
        "--name", NAME, "--icon", str(ROOT / "fox_cswap.ico"),
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
    ]
    for name in DATA_FILES:
        cmd += ["--add-data", f"{ROOT / name};."]
    for name in DATA_FOLDERS:
        cmd += ["--add-data", f"{ROOT / name};{name}"]
    for module in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", module]
    return [*cmd, str(ROOT / "FoXUsageSwap.pyw")]


def install(exe: Path) -> int:
    try:
        target = installer.install(exe, APP_VERSION)
    except PermissionError:
        log(f"Could not replace the installed copy. Quit {TITLE} (tray icon > Quit) and run this again.")
        return 1
    log(f"Installed {APP_VERSION} to {target}")
    log(f"Shortcuts: Desktop and Start Menu ({TITLE})")
    return 0


def main(argv: list[str]) -> int:
    missing = [name for name in (*DATA_FILES, *DATA_FOLDERS) if not (ROOT / name).exists()]
    if missing:
        log(f"Missing files: {', '.join(missing)}")
        return 1
    # Start from an empty work folder; a file still held by a virus scan is skipped, not fatal.
    shutil.rmtree(ROOT / "build", ignore_errors=True)
    result = subprocess.run(build_command(), cwd=ROOT)
    if result.returncode != 0:
        return result.returncode
    exe = ROOT / "dist" / f"{NAME}.exe"
    log(f"Built {exe}")
    return install(exe) if "--install" in argv else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
