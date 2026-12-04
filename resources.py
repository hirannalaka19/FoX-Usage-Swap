"""Locate bundled files (logo, icon, sign-in script) from source or a packaged .exe."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Folder holding bundled data files (PyInstaller unpacks them to _MEIPASS)."""
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else Path(__file__).resolve().parent


def resource_path(name: str) -> Path:
    return resource_dir() / name


def launch_command(script: Path | None = None) -> list[str]:
    """Command that starts this app: the .exe when packaged, else pythonw + script."""
    if is_frozen():
        return [sys.executable]
    script = script or (Path(__file__).resolve().parent / "FoXUsageSwap.pyw")
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return [str(pythonw if pythonw.exists() else exe), str(script)]
