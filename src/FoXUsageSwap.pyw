"""FoX Usage Swap: a small Windows app showing the limits of every cswap account.

Run without a console:  pythonw src/FoXUsageSwap.pyw   (add --tray to start hidden)

    --tray        start hidden in the system tray
    --install     (packaged .exe) install for the current user and start the installed copy
    --uninstall   remove the shortcuts, registry entries and the installed copy
                  (add --purge to also delete the settings and usage history)

Keys: F5 refresh, Ctrl+L show all / only the account in use,
Ctrl+1..9 switch account, Ctrl+B switch to the best one, Ctrl+T always on top,
Ctrl+F search.
Opens on the right monitor; maximize stretches it to full height in place.
Closing the window keeps it running in the system tray (right-click the fox to quit).
Starting it a second time brings the running copy forward instead.
"""

from __future__ import annotations

import gc
import os
import sys
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import antigravity_data  # noqa: E402
import cswap_version  # noqa: E402
import installer  # noqa: E402
import self_update  # noqa: E402
import ui_theme as t  # noqa: E402
from app_system import QUIT_REQUEST  # noqa: E402
from app_window import FoxUsageSwapApp, Services, default_load  # noqa: E402
from resources import is_frozen  # noqa: E402
from system_integration import START_HIDDEN_FLAG, SingleInstance  # noqa: E402
from toasts import PROTOCOL  # noqa: E402
from tray import tray_available  # noqa: E402
from version import APP_VERSION, GITHUB_REPO, RELEASE_ASSET  # noqa: E402

QUIT_WAIT_S = 2.5


def uninstall(args: list[str]) -> None:
    """Close the running copy, then remove the app."""
    instance = SingleInstance()
    if not instance.acquire():
        instance.send(QUIT_REQUEST)
        time.sleep(QUIT_WAIT_S)
    instance.release()
    purge = "--purge" in args
    installer.uninstall(purge_data=purge)
    kept = "" if purge else "\n\nYour settings and usage history were kept in %APPDATA%\\FoXUsageSwap."
    installer.message_box(f"{installer.TITLE} was removed.{kept}")


def leave_now(instance: SingleInstance) -> None:
    """End the process at once on quit (see quit() in app_system.py), after letting go of the
    single-instance lock so the app can be started again right away."""
    instance.release()
    os._exit(0)


def services(instance: SingleInstance, start_hidden: bool) -> Services:
    return Services(
        leave=lambda: leave_now(instance),
        load=default_load, load_antigravity=antigravity_data.Loader(),
        single_instance=instance, start_hidden=start_hidden,
        versions=cswap_version.installed_version,
        app_release=lambda: self_update.fetch_latest(GITHUB_REPO, RELEASE_ASSET),
        app_download=lambda release, progress: self_update.download(release, progress=progress),
        app_swap=((lambda new_exe, sha256: self_update.start_swap(new_exe, sha256=sha256))
                  if self_update.can_self_update() else None),
    )


def main() -> None:
    args = sys.argv[1:]
    exe = Path(sys.executable)
    # Windows starts the app with a foxusageswap:// link when a notification button is clicked. A link
    # can come from anywhere, so when one is present nothing else on the command line is obeyed.
    link = next((a for a in args if a.lower().startswith(f"{PROTOCOL}:")), None)
    if link is None and "--uninstall" in args:
        uninstall(args)
        return
    if link is None and "--install" in args and is_frozen():
        installer.offer_install(exe, APP_VERSION, ask=lambda _text: True)
        return
    instance = SingleInstance()
    if not instance.acquire():
        instance.send(link or "show")      # the running copy shows itself or follows the link
        return
    if installer.should_offer_install(exe, is_frozen()) and installer.offer_install(exe, APP_VERSION):
        instance.release()
        return
    start_hidden = START_HIDDEN_FLAG in args and tray_available()
    t.enable_dpi_awareness()
    t.set_app_id()
    # Python's cycle collector runs in whichever thread happens to allocate. If it frees a Tk font or
    # image in a worker thread, that thread touches Tcl, and Tcl can panic when the thread ends
    # ("called Tcl_Close on channel with refCount > 0"). The app collects on the Tk thread instead.
    gc.disable()
    root = tk.Tk()
    root.withdraw()
    app = FoxUsageSwapApp(root, services(instance, start_hidden))
    root.update_idletasks()
    t.style_titlebar(root)
    if not start_hidden:
        root.deiconify()
    if link:
        root.after(500, lambda: app.handle_request(link))
    root.app = app  # keep a reference for the window's lifetime
    try:
        root.mainloop()
    finally:
        instance.release()
    # Everything is saved by now (quit() writes the settings). Leave without Python's and Tcl's own
    # shutdown: with the tray, hotkey and loader threads still around, tearing Tcl down at exit can
    # abort with a "Fatal Error" box ("alloc: invalid block", "Tcl_Close on channel ...").
    os._exit(0)


if __name__ == "__main__":
    main()
