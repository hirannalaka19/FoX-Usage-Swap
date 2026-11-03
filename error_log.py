"""Write unexpected errors to app.log in the FoXCSwapUsage folder under APPDATA.

The app runs under pythonw (no console), so an error inside a Tk callback or a
worker thread would otherwise vanish without a trace.
"""

from __future__ import annotations

import os
import threading
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

MAX_LOG_BYTES = 256 * 1024


def log_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "FoXCSwapUsage" / "app.log"


def write(text: str, path: Path | None = None) -> None:
    path = path or log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
            path.replace(path.with_suffix(".log.1"))
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')} {text.rstrip()}\n")
    except OSError:
        pass  # logging must never break the app


def log_exception(where: str, exc: BaseException, path: Path | None = None) -> None:
    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    write(f"ERROR in {where}: {detail}", path)


def install(root, notify: Callable[[str], None]) -> None:
    """Route Tk callback and thread errors to the log (and a short on-screen notice)."""

    def tk_error(exc_type, exc, tb) -> None:
        write("ERROR in Tk callback: " + "".join(traceback.format_exception(exc_type, exc, tb)))
        try:
            notify(f"Something went wrong: {exc}. Details in app.log")
        except Exception:
            pass

    def thread_error(args: threading.ExceptHookArgs) -> None:
        write(f"ERROR in thread {args.thread.name if args.thread else '?'}: "
              + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    root.report_callback_exception = tk_error
    threading.excepthook = thread_error
