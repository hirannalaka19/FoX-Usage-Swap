"""The cswap version and updates of the app itself (mixed into the app class).

cswap: the app reads the installed version (`cswap --version`, nothing from the
network) once when it starts, only to warn when cswap is older than this app
needs. It never looks for or installs cswap updates.

The app: looks at its GitHub releases once a day. When a newer one is out it
shows a notice; the packaged .exe downloads it, checks it, closes and reopens
as the new version. A copy run from source opens the release page instead.
"""

from __future__ import annotations

import threading
import time
import webbrowser
from pathlib import Path

import cswap_version as cv
import toasts
import ui_theme as t
from error_log import log_exception
from self_update import Release, UpdateError, is_update
from version import APP_VERSION

APP_RECHECK_S = 24 * 3600
MB = 1024 * 1024


def open_page(url: str) -> None:
    """Open a release page in the browser; anything that is not a GitHub page is ignored."""
    if url.startswith("https://github.com/"):
        webbrowser.open(url)


class UpdatesMixin:
    """Expects the app to provide: root, services, results, toast, settings, switching, refresh(),
    quit(), _report(), _notify_once(), _dialog(), _draw_header(), _redraw_notices(), _login_running()."""

    def _start_updates(self) -> None:
        self.cswap_version: str | None = None
        self.app_release: Release | None = None
        self.app_checking = False
        self.app_checked_at: float | None = None
        self.app_busy = ""                     # "Downloading 40%…" while an app update runs
        self.app_asked: str | None = None      # version the "update now?" question was shown for
        self._read_cswap_version()
        if self.settings.app_updates:
            self._check_app()

    # ----- cswap: the installed version -----
    def cswap_too_old(self) -> bool:
        return cv.older_than(self.cswap_version, cv.MIN_VERSION)

    def _read_cswap_version(self) -> None:
        """`cswap --version` in the background (local only; no update check)."""
        read = self.services.versions
        if read is None:
            return

        def work() -> None:
            try:
                installed = read()
            except Exception as exc:  # a failed read must not take the app down
                log_exception("cswap version", exc)
                installed = None
            self.results.put(("versions", installed))

        threading.Thread(target=work, daemon=True).start()

    def _on_versions(self, installed: str | None) -> None:
        if installed:
            self.cswap_version = installed
        self._redraw_notices()
        self._refresh_settings_dialog()

    def _maybe_recheck_app(self) -> None:
        stale = self.app_checked_at is None or time.monotonic() - self.app_checked_at > APP_RECHECK_S
        if self.settings.app_updates and stale and not self.app_busy:
            self._check_app()

    def _refresh_settings_dialog(self) -> None:
        dialog = getattr(self, "settings_dialog", None)
        if dialog is not None and dialog.winfo_exists():
            dialog.redraw()

    # ----- the app: checking -----
    def app_update_available(self) -> bool:
        return is_update(self.app_release, APP_VERSION)

    def _check_app(self, force: bool = False) -> None:
        """Ask GitHub for the newest release in the background."""
        fetch = self.services.app_release
        if fetch is None:
            return
        if self.app_checking or self.app_busy:
            return
        self.app_checking = True
        self._refresh_settings_dialog()

        def work() -> None:
            try:
                release = fetch()
            except Exception as exc:  # a failed check must not take the app down
                log_exception("app update check", exc)
                release = None
            self.results.put(("app_release", (release, force)))

        threading.Thread(target=work, daemon=True).start()

    def _on_app_result(self, kind: str, payload: object) -> None:
        if kind == "app_release":
            self._on_app_release(*payload)        # type: ignore[misc]
        elif kind == "app_progress":
            self._set_app_busy(f"Downloading the update… {payload}%")
        elif kind == "app_downloaded" and isinstance(payload, Path):
            self._install_app_update(payload)
        elif kind == "app_failed":
            self._set_app_busy("")
            self._report(str(payload), False)

    def _on_app_release(self, release: Release | None, force: bool) -> None:
        self.app_checking = False
        self.app_checked_at = time.monotonic()
        if release is not None:
            self.app_release = release
        self._redraw_notices()
        self._refresh_settings_dialog()
        if self.app_update_available():
            if force:
                self._ask_update_app()
            elif not self._offer_app_update():     # window hidden: a notification with an Update button
                version = self.app_release.version
                self._notify_once(f"app-update|{version}",
                                  f"{t.APP_NAME} {version} is available (you have {APP_VERSION}).",
                                  (toasts.Button("Update", toasts.link("update")),))
        elif force:
            self._report(f"{t.APP_NAME} {APP_VERSION} is the newest version" if release is not None
                         else f"No newer version of {t.APP_NAME} was found on GitHub", True)

    # ----- the app: updating -----
    def _set_app_busy(self, text: str) -> None:
        if text != self.app_busy:
            self.app_busy = text
            self._redraw_notices()
            self._refresh_settings_dialog()

    def _offer_app_update(self) -> bool:
        """Ask "update now?" once per new version, when the window is open. True when asked."""
        release = self.app_release
        if not self.app_update_available() or release is None or self.app_busy:
            return False
        if self.app_asked == release.version or not self._window_visible():
            return False
        self._ask_update_app()
        return True

    def _ask_update_app(self) -> None:
        release = self.app_release
        if release is not None:
            self.app_asked = release.version
        if self.app_busy:
            self.toast.show("The update is already downloading", "info")
        elif not self.app_update_available() or release is None:
            self._check_app(force=True)
        elif self.services.app_swap is None or self.services.app_download is None:
            self._dialog(title=f"{t.APP_NAME} {release.version} is available",
                         body=("This copy runs from its source files, so it cannot replace itself. Open the "
                               "release page to download the new version, or update the files with git pull."),
                         confirm="Open the release page", on_confirm=lambda _v: open_page(release.page))
        elif self.switching or self._login_running():
            self.toast.show("Wait for the current switch or sign-in to finish", "info")
        else:
            size = f"{release.size / MB:.0f} MB"
            self._dialog(title=f"{t.APP_NAME} {release.version} is available",
                         body=(f"You have {APP_VERSION}. Update now? The app downloads the new version from GitHub "
                               f"({size}), installs it and restarts by itself. Your settings and accounts stay "
                               "as they are."),
                         confirm="Download and update", on_confirm=lambda _v: self._start_app_download(release))

    def _start_app_download(self, release: Release) -> None:
        download = self.services.app_download
        self._set_app_busy("Downloading the update… 0%")
        last = {"pct": 0}

        def progress(done: int, total: int) -> None:
            pct = int(done * 100 / total) if total else 0
            if pct >= last["pct"] + 5:
                last["pct"] = pct
                self.results.put(("app_progress", pct))

        def work() -> None:
            try:
                self.results.put(("app_downloaded", download(release, progress)))
            except UpdateError as exc:
                self.results.put(("app_failed", str(exc)))
            except Exception as exc:
                log_exception("app update download", exc)
                self.results.put(("app_failed", f"The update failed: {exc}"))

        threading.Thread(target=work, daemon=True).start()

    def _install_app_update(self, new_exe: Path) -> None:
        """Hand over to the script that swaps the .exe once this copy has closed, then quit."""
        release = self.app_release
        try:
            self.services.app_swap(new_exe, release.sha256 if release is not None else None)
        except UpdateError as exc:
            self._set_app_busy("")
            self._report(str(exc), False)
            return
        self._set_app_busy("Restarting to finish the update…")
        self.root.after(400, self.quit)
