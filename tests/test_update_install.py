"""Tests for the app's own update, the installer helpers, notifications, icons and chart peaks."""

import hashlib
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))      # release.py, build_exe.py

import app_settings as cfg  # noqa: E402
import gemini_store  # noqa: E402
import history as hist  # noqa: E402
import installer  # noqa: E402
import self_update as su  # noqa: E402
import toasts  # noqa: E402
import tray  # noqa: E402
import ui_icons as icons  # noqa: E402
import ui_plan  # noqa: E402
from version import APP_VERSION, GITHUB_REPO, RELEASE_ASSET  # noqa: E402

ASSET = "FoXUsageSwap.exe"
PAYLOAD = b"x" * su.MIN_BYTES
SHA = hashlib.sha256(PAYLOAD).hexdigest()
REAL_GEMINI_DIR = gemini_store.data_dir            # conftest points it at a temp folder for the tests
URL = "https://github.com/example/app/releases/download/v1.2.0/FoXUsageSwap.exe"


def release_json(**changes):
    asset = {"name": ASSET, "browser_download_url": URL, "size": len(PAYLOAD), "digest": f"sha256:{SHA}"}
    data = {"tag_name": "v1.2.0", "html_url": "https://github.com/example/app/releases/tag/v1.2.0",
            "body": "What is new", "assets": [asset]}
    return {**data, **changes}


def release(**changes):
    values = {"version": "1.2.0", "tag": "v1.2.0", "url": URL, "size": len(PAYLOAD), "sha256": SHA,
              "page": "https://github.com/example/app/releases/tag/v1.2.0", "notes": ""}
    return su.Release(**{**values, **changes})


class FakeResponse:
    """Stands in for an open HTTP response."""

    def __init__(self, body):
        self.body, self.at = body, 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self, size=-1):
        chunk = self.body[self.at:] if size < 0 else self.body[self.at:self.at + size]
        self.at += len(chunk)
        return chunk


def serving(body, seen=None):
    def opener(request, timeout=None):
        if seen is not None:
            seen.append((request.full_url, dict(request.header_items()), timeout))
        return FakeResponse(body)
    return opener


def failing(_request, timeout=None):
    raise OSError("offline")


# ---------- self update: reading a release ----------

def test_version_file_names_the_release_asset():
    assert su.parse_version(APP_VERSION) is not None and GITHUB_REPO.count("/") == 1
    assert RELEASE_ASSET == installer.EXE_NAME


def test_parse_release_picks_the_exe_and_its_checksum():
    found = su.parse_release(release_json(), ASSET)
    assert (found.version, found.tag, found.url, found.size, found.sha256) == ("1.2.0", "v1.2.0", URL, len(PAYLOAD), SHA)
    assert found.page.endswith("/v1.2.0") and found.notes == "What is new"


@pytest.mark.parametrize("data", [
    None, [], {}, release_json(draft=True), release_json(prerelease=True), release_json(tag_name="nightly"),
    release_json(assets=[]), release_json(assets="none"),
    release_json(assets=[{"name": "other.zip", "browser_download_url": URL, "size": 5}]),
    release_json(assets=[{"name": ASSET, "browser_download_url": "http://insecure.example/app.exe", "size": 5}]),
    release_json(assets=[{"name": ASSET, "browser_download_url": URL, "size": "big"}]),
], ids=["none", "list", "empty", "draft", "prerelease", "no-version", "no-assets", "bad-assets", "other-asset",
        "http-link", "bad-size"])
def test_parse_release_refuses_what_it_cannot_use(data):
    assert su.parse_release(data, ASSET) is None


def test_parse_release_without_a_checksum_still_works():
    data = release_json(assets=[{"name": ASSET, "browser_download_url": URL, "size": 9, "digest": "md5:abc"}])
    assert su.parse_release(data, ASSET).sha256 is None


def test_is_update_compares_versions():
    assert su.is_update(release(version="1.2.0"), "1.1.0")
    assert not su.is_update(release(version="1.1.0"), "1.1.0") and not su.is_update(None, "1.1.0")


def test_fetch_latest_asks_github_without_personal_details():
    import json
    seen = []
    found = su.fetch_latest("example/app", ASSET, opener=serving(json.dumps(release_json()).encode(), seen))
    url, headers, timeout = seen[0]
    assert found.version == "1.2.0" and url == "https://api.github.com/repos/example/app/releases/latest"
    assert timeout == su.API_TIMEOUT_S and "@" not in " ".join(headers.values())


def test_fetch_latest_is_quiet_about_failures():
    assert su.fetch_latest("example/app", ASSET, opener=failing) is None          # offline, private repo, 404
    assert su.fetch_latest("example/app", ASSET, opener=serving(b"<html>not json")) is None


# ---------- self update: downloading ----------

def test_download_verifies_and_reports_progress(tmp_path):
    steps = []
    path = su.download(release(), tmp_path, opener=serving(PAYLOAD), progress=lambda done, total: steps.append((done, total)))
    assert path == tmp_path / "FoXUsageSwap-1.2.0.exe" and path.read_bytes() == PAYLOAD
    assert steps[-1] == (len(PAYLOAD), len(PAYLOAD)) and not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize("found,body,message", [
    (release(sha256="0" * 64), PAYLOAD, "does not match the checksum"),
    (release(), PAYLOAD[:-10], "cut short"),
    (release(), PAYLOAD + b"more", "larger than GitHub said"),
    (release(url="https://evil.example/FoXUsageSwap.exe"), PAYLOAD, "does not point at GitHub"),
    (release(url="https://github.com.evil.example/app.exe"), PAYLOAD, "does not point at GitHub"),
    (release(size=100), PAYLOAD, "unexpected size"),
    (release(size=su.MAX_BYTES + 1), PAYLOAD, "unexpected size"),
], ids=["checksum", "short", "long", "other-host", "lookalike-host", "tiny", "huge"])
def test_download_refuses_a_file_that_is_not_what_github_described(tmp_path, found, body, message):
    with pytest.raises(su.UpdateError, match=message):
        su.download(found, tmp_path, opener=serving(body))
    assert not list(tmp_path.iterdir())                           # nothing half-downloaded is left behind


def test_download_reports_a_network_failure(tmp_path):
    with pytest.raises(su.UpdateError, match="The download failed"):
        su.download(release(), tmp_path, opener=failing)


def test_download_refuses_a_release_without_checksum(tmp_path):
    with pytest.raises(su.UpdateError, match="no checksum"):
        su.download(release(sha256=None), tmp_path, opener=serving(PAYLOAD))
    assert not list(tmp_path.iterdir())


class Redirected(FakeResponse):
    def geturl(self):
        return "https://evil.example/FoXUsageSwap.exe"


def test_download_refuses_a_redirect_away_from_github(tmp_path):
    with pytest.raises(su.UpdateError, match="redirected away from GitHub"):
        su.download(release(), tmp_path, opener=lambda _request, timeout=None: Redirected(PAYLOAD))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("url,allowed", [
    ("https://github.com/example/app/releases/download/v1/app.exe", True),
    ("https://objects.githubusercontent.com/some/file", True),
    ("https://release-assets.githubusercontent.com/some/file", True),
    ("http://github.com/example/app/releases/download/v1/app.exe", False),
    ("https://github.com.evil.example/app.exe", False),
    ("https://evil.example/github.com/app.exe", False),
    ("file:///C:/app.exe", False),
])
def test_only_https_github_hosts_are_followed(url, allowed):
    assert su._host_allowed(url) is allowed
    handler = su._GitHubOnly()
    request = su.urllib.request.Request("https://github.com/example/app/releases/download/v1/app.exe")
    if allowed:
        assert handler.redirect_request(request, None, 302, "Found", {}, url).full_url == url
    else:
        with pytest.raises(su.urllib.error.URLError):
            handler.redirect_request(request, None, 302, "Found", {}, url)


def test_a_release_must_come_from_the_same_github_account():
    import json
    body = json.dumps(release_json()).encode()
    assert su.fetch_latest("example/app", ASSET, opener=serving(body)) is not None
    assert su.fetch_latest("Example/renamed-since", ASSET, opener=serving(body)) is not None   # a renamed repo
    assert su.fetch_latest("someone/app", ASSET, opener=serving(body)) is None


@pytest.mark.parametrize("url", [
    "https://github.com/example/app/archive/main.zip",
    "https://github.com/example/releases/download/v1/app.exe",
    "https://github.com/example/app/releases/download/",
    "https://github.com/someone/app/releases/download/v1/x?u=/example/app/releases/download/",
    "https://github.com.evil.example/example/app/releases/download/v1/app.exe",
    "https://evil.example/https://github.com/example/app/releases/download/v1/app.exe",
])
def test_links_that_are_not_release_downloads_of_the_account_are_refused(url):
    assert not su.from_owner(release(url=url), "example/app")


# ---------- self update: swapping the exe ----------

def test_swap_command_passes_paths_as_arguments():
    cmd = su.swap_command(Path("C:/new app.exe"), Path("C:/Programs/app.exe"), Path("C:/u/app_update.ps1"), 4321, SHA)
    assert cmd[0] == "powershell.exe" and "-File" in cmd and cmd[cmd.index("-ProcessId") + 1] == "4321"
    assert cmd[cmd.index("-Sha256") + 1] == SHA
    assert cmd[cmd.index("-Source") + 1] == str(Path("C:/new app.exe"))
    assert cmd[cmd.index("-Target") + 1] == str(Path("C:/Programs/app.exe"))


def test_start_swap_copies_the_script_and_starts_it(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(su, "update_dir", lambda: tmp_path / "update")
    monkeypatch.setattr(su.subprocess, "Popen", lambda cmd, **kwargs: started.append(cmd) or "proc")
    assert su.start_swap(tmp_path / "new.exe", tmp_path / "app.exe", pid=77, sha256=SHA) == "proc"
    script = tmp_path / "update" / su.UPDATE_SCRIPT
    text = script.read_text(encoding="utf-8")
    assert "Wait-Process" in text and "Get-FileHash" in text         # the script checks the file again itself
    assert started[0][started[0].index("-File") + 1] == str(script)


def test_start_swap_turns_os_errors_into_update_errors(tmp_path, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise OSError("blocked")
    monkeypatch.setattr(su, "update_dir", lambda: tmp_path / "update")
    monkeypatch.setattr(su.subprocess, "Popen", refuse)
    with pytest.raises(su.UpdateError, match="Could not start the updater"):
        su.start_swap(tmp_path / "new.exe", tmp_path / "app.exe", sha256=SHA)


@pytest.mark.parametrize("digest", [None, "", "abc", "g" * 64, SHA.upper() + "0"],
                         ids=["none", "empty", "short", "not-hex", "long"])
def test_start_swap_needs_a_real_checksum(tmp_path, monkeypatch, digest):
    monkeypatch.setattr(su.subprocess, "Popen", lambda *_a, **_k: pytest.fail("must not start"))
    with pytest.raises(su.UpdateError, match="no valid checksum"):
        su.start_swap(tmp_path / "new.exe", tmp_path / "app.exe", sha256=digest)


def test_only_the_packaged_app_updates_itself(monkeypatch):
    monkeypatch.setattr(su, "is_frozen", lambda: False)
    assert su.can_self_update() is False
    monkeypatch.setattr(su, "is_frozen", lambda: True)
    assert su.can_self_update() is True


# ---------- installer ----------

@pytest.fixture
def user_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    return tmp_path


def test_install_location_and_installed_apps_entry(user_folders):
    exe = installer.installed_exe()
    assert exe == user_folders / "local" / "Programs" / "FoX Usage Swap" / "FoXUsageSwap.exe"
    values = installer.uninstall_values(exe, "1.1.0")
    assert values["DisplayName"] == "FoX Usage Swap" and values["DisplayVersion"] == "1.1.0"
    assert values["UninstallString"].endswith('FoXUsageSwap.exe" --uninstall') and values["NoModify"] == 1
    assert installer.is_installed_copy(exe) and not installer.is_installed_copy(user_folders / "Downloads" / "x.exe")


def test_a_downloaded_copy_offers_to_install_once(user_folders):
    download = user_folders / "Downloads" / "FoXUsageSwap.exe"
    assert installer.should_offer_install(download, frozen=True)
    assert not installer.should_offer_install(download, frozen=False)                  # run from source
    assert not installer.should_offer_install(installer.installed_exe(), frozen=True)  # already installed
    assert installer.offer_install(download, "1.1.0", ask=lambda _text: False) is False
    assert installer.portable_marker().exists()                                        # "No" is remembered
    assert not installer.should_offer_install(download, frozen=True)


def test_offer_install_installs_and_starts_the_installed_copy(user_folders, monkeypatch):
    calls, asked = [], []
    target = installer.installed_exe()
    monkeypatch.setattr(installer, "install", lambda exe, version: calls.append(("install", exe, version)) or target)
    monkeypatch.setattr(installer.subprocess, "Popen", lambda cmd, **_kw: calls.append(("start", cmd)))
    download = user_folders / "Downloads" / "FoXUsageSwap.exe"
    assert installer.offer_install(download, "1.1.0", ask=lambda text: asked.append(text) or True) is True
    assert calls == [("install", download, "1.1.0"), ("start", [str(target)])]
    assert "Install FoX Usage Swap 1.1.0?" in asked[0] and not installer.portable_marker().exists()


def test_offer_install_explains_a_running_copy(user_folders, monkeypatch):
    said = []

    def busy(_exe, _version):
        raise PermissionError("in use")
    monkeypatch.setattr(installer, "install", busy)
    monkeypatch.setattr(installer, "message_box", lambda text, title="": said.append(text))
    assert installer.offer_install(user_folders / "x.exe", "1.1.0", ask=lambda _text: True) is True
    assert "Quit it from the tray icon" in said[0]


def test_register_shell_writes_the_app_id_and_link_type(tmp_path, monkeypatch):
    written = {}
    monkeypatch.setattr(installer, "_write_key", lambda path, values: written.update({path: values}))
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"png")
    assert installer.register_shell(["C:\\Apps\\FoX Usage Swap\\FoXUsageSwap.exe"], icon) is True
    assert written[installer.APP_ID_KEY] == {"DisplayName": "FoX Usage Swap", "IconUri": str(icon)}
    assert written[installer.PROTOCOL_KEY]["URL Protocol"] == ""
    command = written[installer.PROTOCOL_KEY + r"\shell\open\command"][""]
    assert command == '"C:\\Apps\\FoX Usage Swap\\FoXUsageSwap.exe" "%1"'     # the link stays one argument


def test_only_the_installed_copy_takes_over_the_registration(user_folders, monkeypatch):
    download = user_folders / "Downloads" / "FoXUsageSwap.exe"
    monkeypatch.setattr(installer, "shell_registered", lambda: True)
    assert installer.should_register_shell(installer.installed_exe(), frozen=True)
    assert not installer.should_register_shell(download, frozen=True)        # a portable copy leaves it alone
    assert not installer.should_register_shell(Path("C:/Python/pythonw.exe"), frozen=False)
    monkeypatch.setattr(installer, "shell_registered", lambda: False)
    assert installer.should_register_shell(download, frozen=True)            # nothing there yet: fill it in


def test_a_full_uninstall_also_removes_the_saved_gemini_logins(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folders = installer.data_folders()
    assert tmp_path / "FoXUsageSwap" in folders                                   # settings and history
    assert any(REAL_GEMINI_DIR().is_relative_to(folder) for folder in folders)    # Gemini accounts and logins


def test_uninstall_cleanup_gets_folders_as_data(tmp_path):
    env = installer.cleanup_env([tmp_path / "FoX Usage Swap", tmp_path / "odd %TEMP% & name"], 4321, base={})
    assert env == {"FOX_PID": "4321", "FOX_FOLDERS": f"{tmp_path / 'FoX Usage Swap'}|{tmp_path / 'odd %TEMP% & name'}"}
    assert "$env:FOX_FOLDERS" in installer.CLEANUP_SCRIPT and str(tmp_path) not in installer.CLEANUP_SCRIPT


def test_deleting_a_registry_tree_cannot_loop(monkeypatch):
    import winreg
    deleted = []
    children = {"Root": ["A", "B"], "Root\\A": ["Deep"], "Root\\B": [], "Root\\A\\Deep": []}
    monkeypatch.setattr(installer, "_subkeys", lambda path: children[path])

    def refuse(_hive, path):
        deleted.append(path)
        raise OSError("denied")
    monkeypatch.setattr(winreg, "DeleteKey", refuse)
    installer._delete_tree("Root")                                   # every delete fails: still returns
    assert deleted == ["Root\\A\\Deep", "Root\\A", "Root\\B", "Root"]


def test_register_shell_reports_a_registry_failure(monkeypatch):
    def refuse(_path, _values):
        raise OSError("denied")
    monkeypatch.setattr(installer, "_write_key", refuse)
    assert installer.register_shell(["app.exe"], None) is False


def test_notification_icon_is_copied_once(tmp_path):
    source = tmp_path / "logo.png"
    source.write_bytes(b"logo-bytes")
    copy = installer.notification_icon(source, tmp_path / "data")
    assert copy == tmp_path / "data" / "icon.png" and copy.read_bytes() == b"logo-bytes"
    assert installer.notification_icon(source, tmp_path / "data") == copy
    assert installer.notification_icon(tmp_path / "missing.png", tmp_path / "other") is None


# ---------- notifications ----------

def test_links_round_trip():
    assert toasts.link("switch", 6) == "foxusageswap://switch/6" and toasts.link("best") == "foxusageswap://best"
    assert toasts.parse_link("foxusageswap://switch/6") == ("switch", 6)
    assert toasts.parse_link("FoXUsageSwap://Best/") == ("best",)
    assert toasts.parse_link("foxusageswap://") == ("show",)
    assert toasts.parse_link("foxusageswap://switch/6?k=abc") == ("switch", 6)
    assert toasts.link("best", key="abc") == "foxusageswap://best?k=abc" and toasts.link("best", key="") == toasts.link("best")
    for command in ("show", "update"):
        assert toasts.parse_link(toasts.link(command)) == (command,)


@pytest.mark.parametrize("text", ["show", "https://example.com", "foxusageswap://switch/abc", "foxusageswap://switch",
                                  "foxusageswap://switch/1/2", "foxusageswap://quit", "foxusageswap://remove/3",
                                  "foxusageswap://best/extra", "foxusageswap://switch/\u00b2",
                                  "foxusageswap://switch/\u0663", "foxusageswap://switch/12345",
                                  "foxusageswap://switch/-1", "foxusageswap://switch/3 --uninstall"])
def test_links_that_are_not_commands_are_ignored(text):
    assert toasts.parse_link(text) is None


def test_only_links_with_this_runs_key_are_trusted():
    key, other = toasts.new_key(), toasts.new_key()
    assert key != other and len(key) >= 16
    assert toasts.trusted(toasts.link("switch", 6, key=key), key)
    assert toasts.link_key("foxusageswap://best?x=1&k=abc#frag") == "abc" and toasts.link_key("foxusageswap://best") == ""
    for forged in (toasts.link("switch", 6), toasts.link("switch", 6, key=other), "foxusageswap://switch/6?k=",
                   f"foxusageswap://switch/6?kk={key}", "foxusageswap://switch/6?k=\u00e9"):
        assert not toasts.trusted(forged, key)
    assert not toasts.trusted(toasts.link("best"), "")                # no key yet: nothing is trusted


def test_toast_xml_escapes_text_and_limits_buttons():
    buttons = tuple(toasts.Button(f"B{i} <&>", toasts.link("switch", i)) for i in range(5))
    xml = toasts.toast_xml("FoX Usage Swap", 'a <b> & "c"\nsecond\nthird\nfourth', buttons)
    assert "<text>a &lt;b&gt; &amp; \"c\"</text>" in xml and "fourth" not in xml
    assert xml.count("<action ") == toasts.MAX_BUTTONS and 'arguments="foxusageswap://switch/0"' in xml
    assert "B0 &lt;&amp;&gt;" in xml and xml.startswith('<toast activationType="protocol" launch="foxusageswap://show">')


def test_toast_xml_is_well_formed():
    from xml.dom import minidom
    xml = toasts.toast_xml("Title & more", "It's <done>", (toasts.Button('Say "hi"', toasts.link("show")),))
    doc = minidom.parseString(xml)
    assert doc.documentElement.tagName == "toast"
    assert doc.getElementsByTagName("action")[0].getAttribute("content") == 'Say "hi"'


def test_show_hands_the_text_over_through_the_environment(monkeypatch):
    started = []
    monkeypatch.setattr(toasts.subprocess, "Popen", lambda cmd, **kwargs: started.append((cmd, kwargs)))
    assert toasts.show("FoX Usage Swap", "work is at 96%", (toasts.Button("Open", toasts.link("show")),)) is True
    cmd, kwargs = started[0]
    assert "work is at 96%" not in " ".join(cmd)                   # never spliced into the command line
    assert "work is at 96%" in kwargs["env"]["FOX_TOAST_XML"] and kwargs["env"]["FOX_TOAST_APP"] == toasts.APP_ID


def test_show_reports_when_powershell_cannot_start(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise OSError("missing")
    monkeypatch.setattr(toasts.subprocess, "Popen", refuse)
    assert toasts.show("title", "message") is False


# ---------- quiet hours and the new settings ----------

@pytest.mark.parametrize("setting,hour,quiet", [
    ("off", 23, False), ("22-7", 22, True), ("22-7", 23, True), ("22-7", 0, True), ("22-7", 6, True),
    ("22-7", 7, False), ("22-7", 12, False), ("0-8", 0, True), ("0-8", 7, True), ("0-8", 8, False),
    ("0-8", 23, False), ("9-17", 10, False), ("nonsense", 3, False),
])
def test_quiet_hours(setting, hour, quiet):
    assert cfg.in_quiet_hours(setting, hour) is quiet


def test_new_settings_are_validated():
    good = cfg.from_dict({"quiet_hours": "23-6", "view": "all", "on_close": "tray", "auto_weekly_pct": 95,
                          "bubble": True, "bubble_x": 2600, "bubble_y": 40, "signin_browser": True,
                          "auto_leave_unknown": True, "tray_number": True, "taskbar_progress": False,
                          "strip": "top", "strip_gap": 420})
    assert (good.quiet_hours, good.view, good.on_close, good.auto_weekly_pct) == ("23-6", "all", "tray", 95)
    assert (good.strip, good.strip_gap) == ("top", 420)
    assert (good.bubble, good.bubble_x, good.bubble_y, good.signin_browser) == (True, 2600, 40, True)
    assert (good.auto_leave_unknown, good.tray_number, good.taskbar_progress) == (True, True, False)
    bad = cfg.from_dict({"quiet_hours": "1-2", "view": "grid", "on_close": "hide", "auto_weekly_pct": 50,
                         "bubble": "yes", "bubble_x": "left", "bubble_y": 10 ** 9, "signin_browser": 1,
                         "tray_number": "yes", "strip": "bottom", "strip_gap": -5})
    defaults = cfg.AppSettings()
    assert (bad.quiet_hours, bad.view, bad.on_close, bad.auto_weekly_pct) == \
        ("off", defaults.view, "ask", 100)
    assert (bad.tray_number, bad.strip, bad.strip_gap) == (False, "off", None)
    assert cfg.from_dict({"close_to_tray": False}).on_close == "quit"           # the choice made before 1.2
    assert cfg.from_dict({"close_to_tray": True}).on_close == "ask"
    assert (bad.bubble, bad.bubble_x, bad.bubble_y, bad.signin_browser) == (False, None, None, False)
    assert defaults.view == "focus" and not defaults.tray_number and defaults.taskbar_progress


# ---------- chart peaks and the history file ----------

def test_peak_points_keep_the_highest_reading_per_bucket():
    points = ((0.01, 10.0), (0.2, 80.0), (0.24, 30.0), (0.6, 5.0), (0.99, 40.0), (1.0, 55.0))
    assert hist.peak_points(points, 4) == ((0.125, 80.0), (0.625, 5.0), (0.875, 55.0))
    assert hist.peak_points(points, 0) == points and hist.peak_points((), 4) == ()


def test_history_peaks_and_csv_export(tmp_path):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    lines = []
    for hours_ago, pct in ((30, 20), (29, 90), (5, 10), (4, 60), (3, 15)):
        stamp = int((now - timedelta(hours=hours_ago)).timestamp())
        lines.append(f'{{"t":{stamp},"e":"work@example.com","w":{{"5h":{pct},"7d":{pct / 2}}}}}')
    path = tmp_path / "history.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    history = hist.History(path, now=now)
    assert [pct for _x, pct in history.peaks("work@example.com", "5h", now, 7, 7)] == [90.0, 60.0]
    out = tmp_path / "out.csv"
    assert history.export_csv(out) == 10
    rows = out.read_text(encoding="utf-8").splitlines()
    assert rows[0] == "time_utc,account,limit,percent_used" and rows[1].endswith(",work@example.com,5h,20")
    assert hist.KEEP_DAYS >= 30                                      # the 30-day chart needs them


# ---------- icons ----------

def glyphs():
    return {name: value for name, value in vars(icons).items() if name.isupper() and isinstance(value, str)}


def test_every_icon_is_one_private_use_glyph_and_none_repeats():
    found = glyphs()
    assert len(found) >= 20 and len(set(found.values())) == len(found)
    assert all(len(g) == 1 and 0xE000 <= ord(g) <= 0xF8FF for g in found.values())


def test_status_tags_have_icons():
    assert icons.pill_icon("ACTIVE") == icons.CHECK and icons.pill_icon("MAIN") == icons.STAR
    assert icons.pill_icon("BEST NEXT") == icons.ARROW_UP and icons.pill_icon("PAUSED") == icons.PAUSE
    assert icons.pill_icon("FABLE") == icons.CHIP                    # anything else is a model name


def test_every_plan_kind_has_its_own_icon():
    kinds = ("free", "pro", "max", "team", "enterprise", "lapsed", "other")
    assert len({ui_plan.plan_glyph(kind) for kind in kinds}) == len(kinds)
    assert ui_plan.plan_glyph("free") == icons.PERSON and ui_plan.plan_glyph("pro") == icons.BOLT
    assert ui_plan.plan_glyph("ultra") is None                       # the gem is drawn, not a font glyph
    assert ui_plan.plan_glyph("something new") == icons.CIRCLE


def test_the_ultra_gem_is_drawn_in_the_asked_colour():
    gem = ui_plan.render_gem(22, "#ff8a3d")
    assert gem.size == (22, 22) and gem.mode == "RGBA"
    raw = gem.tobytes()
    solid = [raw[i:i + 4] for i in range(0, len(raw), 4) if raw[i + 3] > 200]
    assert 20 < len(solid) < 22 * 22 / 2                             # an outline, not a filled shape
    assert all(abs(p[0] - 0xff) < 12 and abs(p[1] - 0x8a) < 12 and abs(p[2] - 0x3d) < 12 for p in solid)


# ---------- tray icon ----------

def test_tray_icon_shows_the_number_when_there_is_one(tmp_path):
    logo = Path(__file__).resolve().parents[1] / "assets" / "logo.png"
    plain = tray.make_icon_image(logo, "ok")
    numbered = tray.make_icon_image(logo, "warn", "61")
    assert numbered.size == plain.size and numbered.tobytes() != plain.tobytes()
    assert tray.number_icon("100", "bad").size == numbered.size      # three digits still fit the tile
    assert tray.number_icon("61", "ok").tobytes() != tray.number_icon("61", "bad").tobytes()


# ---------- release helper ----------

def test_everything_the_exe_bundles_is_where_the_build_looks():
    import build_exe
    import resources
    assert all(path.exists() for path in (*build_exe.DATA_FILES, *build_exe.DATA_FOLDERS))
    assert {path.name for path in build_exe.DATA_FILES} == {"logo.png", "logo.ico", "claude.png", "gemini.png",
                                                          "account_login.ps1",
                                                          "app_update.ps1"}
    for name in ("logo.png", "logo.ico", "fonts", "app_update.ps1", "account_login.ps1"):
        assert resources.resource_path(name).exists(), name                  # found from source, too
    assert build_exe.build_command()[-1].endswith("FoXUsageSwap.pyw")


def test_the_build_leaves_out_libraries_the_app_never_imports():
    import build_exe
    command = build_exe.build_command()
    left_out = [command[i + 1] for i, part in enumerate(command) if part == "--exclude-module"]
    assert left_out == ["numpy", "yaml", "charset_normalizer"]
    sources = "\n".join(path.read_text(encoding="utf-8") for path in build_exe.SRC.glob("*.py*"))
    for module in left_out:
        assert f"import {module}" not in sources and f"from {module}" not in sources


def test_release_helper_bumps_only_the_version_line():
    import release
    text = '"""doc"""\n\nAPP_VERSION = "1.1.0"\nGITHUB_REPO = "example/app"\n'
    assert release.current_version(text) == "1.1.0"
    assert release.with_version(text, "1.2.0") == text.replace("1.1.0", "1.2.0")
    assert release.current_version(Path(release.VERSION_FILE).read_text(encoding="utf-8")) == APP_VERSION
    with pytest.raises(release.ReleaseError):
        release.current_version("nothing here")


@pytest.mark.parametrize("new,ok", [("1.1.0", True), ("1.2.0", True), ("2.0.0", True), ("1.10.0", True),
                                    ("1.0.9", False), ("v1.2.0", False), ("1.2", False), ("1.2.0; rm", False)])
def test_release_helper_checks_the_version(new, ok):
    import release
    if ok:
        release.check_version(new, "1.1.0")
    else:
        with pytest.raises(release.ReleaseError):
            release.check_version(new, "1.1.0")


def test_release_helper_refuses_a_dirty_tree_or_a_used_tag(monkeypatch):
    import release
    answers = {("status", "--porcelain"): " M app_window.py", ("tag", "--list", "v1.2.0"): "",
               ("ls-remote", "--tags", "origin", "refs/tags/v1.2.0"): ""}
    monkeypatch.setattr(release, "git", lambda *args: answers[args])
    with pytest.raises(release.ReleaseError, match="uncommitted"):
        release.check_repo("v1.2.0")
    answers.update({("status", "--porcelain"): "", ("tag", "--list", "v1.2.0"): "v1.2.0"})
    with pytest.raises(release.ReleaseError, match="already exists here"):
        release.check_repo("v1.2.0")
    answers[("tag", "--list", "v1.2.0")] = ""
    release.check_repo("v1.2.0")
    answers[("ls-remote", "--tags", "origin", "refs/tags/v1.2.0")] = "abc123\trefs/tags/v1.2.0"
    with pytest.raises(release.ReleaseError, match="already exists on GitHub"):
        release.check_repo("v1.2.0")
