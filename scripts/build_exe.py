"""Build dist/FoXUsageSwap.exe: one file, no console, no Python needed to run it.

    python scripts/build_exe.py              build only
    python scripts/build_exe.py --install    build, copy to your user Programs folder, create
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

ROOT = Path(__file__).resolve().parents[1]
SRC, ASSETS = ROOT / "src", ROOT / "assets"
sys.path.insert(0, str(SRC))

import installer  # noqa: E402
from version import APP_VERSION  # noqa: E402

NAME = "FoXUsageSwap"
TITLE = "FoX Usage Swap"
# Bundled next to each other at the root of the .exe, where resources.resource_path() looks.
DATA_FILES = (ASSETS / "logo.png", ASSETS / "logo.ico", ASSETS / "claude.png", ASSETS / "gemini.png",
              SRC / "account_login.ps1", SRC / "app_update.ps1")
DATA_FOLDERS = (ASSETS / "fonts",)
HIDDEN_IMPORTS = ("pystray._win32", "PIL._tkinter_finder")
# Optional helpers of the libraries the app uses, bundled only when they happen to be installed on the
# PC that builds (numpy alone adds 10 MB). The app never imports them, so they are left out and the
# .exe is the same size wherever it is built.
EXCLUDED_MODULES = ("numpy", "yaml", "charset_normalizer")


def log(message: str) -> None:
    sys.stdout.write(message + "\n")


def build_command() -> list[str]:
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
        "--name", NAME, "--icon", str(ASSETS / "logo.ico"), "--paths", str(SRC),
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
    ]
    for path in DATA_FILES:
        cmd += ["--add-data", f"{path};."]
    for path in DATA_FOLDERS:
        cmd += ["--add-data", f"{path};{path.name}"]
    for module in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", module]
    for module in EXCLUDED_MODULES:
        cmd += ["--exclude-module", module]
    return [*cmd, str(SRC / "FoXUsageSwap.pyw")]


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
    missing = [path.relative_to(ROOT).as_posix() for path in (*DATA_FILES, *DATA_FOLDERS) if not path.exists()]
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
