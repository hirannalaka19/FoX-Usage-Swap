"""Locate bundled files (logo, icon, fonts, helper scripts) from source or a packaged .exe.

In the packaged .exe everything sits in one folder. From source, the helper
scripts are next to the code in src/ and the logo, icon and fonts are in assets/.
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


SOURCE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = SOURCE_DIR.parent / "assets"


def resource_dirs() -> tuple[Path, ...]:
    """Folders holding bundled data files (PyInstaller unpacks them to _MEIPASS)."""
    bundle = getattr(sys, "_MEIPASS", None)
    return (Path(bundle),) if bundle else (SOURCE_DIR, ASSETS_DIR)


def resource_path(name: str) -> Path:
    """The file or folder `name`, from the first place that has it."""
    folders = resource_dirs()
    return next((folder / name for folder in folders if (folder / name).exists()), folders[0] / name)


def launch_command(script: Path | None = None) -> list[str]:
    """Command that starts this app: the .exe when packaged, else pythonw + script."""
    if is_frozen():
        return [sys.executable]
    script = script or (SOURCE_DIR / "FoXUsageSwap.pyw")
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return [str(pythonw if pythonw.exists() else exe), str(script)]
