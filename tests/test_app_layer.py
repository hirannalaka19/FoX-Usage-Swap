"""Tests for settings, ordering, monitors, window placement, tray icon image."""

import queue
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app_settings as cfg  # noqa: E402
import monitors as mon  # noqa: E402
import tray  # noqa: E402
from window_manager import Geometry, initial_geometry, parse_geometry  # noqa: E402

LEFT = mon.Monitor(0, 0, 2560, 1392, primary=True)
RIGHT = mon.Monitor(2560, 0, 5120, 1392)


# ---------- settings ----------

def test_settings_round_trip(tmp_path):
    path = tmp_path / "s.json"
    original = cfg.AppSettings(x=3000, y=200, height=700, pinned=True, expanded=("a@x.com",),
                               order=("b@x.com", "a@x.com"), notified=("k1",))
    assert cfg.save(original, path)
    assert cfg.load(path) == original


def test_settings_defaults_for_missing_or_broken_file(tmp_path):
    assert cfg.load(tmp_path / "missing.json") == cfg.AppSettings()
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    assert cfg.load(bad) == cfg.AppSettings()


def test_settings_reject_bad_values():
    s = cfg.from_dict({"x": "left", "y": True, "height": 5, "pinned": "yes",
                       "close_to_tray": False, "expanded": ["A@X.com", 3], "order": ["B@x.com", "b@x.com", 7]})
    assert (s.x, s.y, s.height, s.pinned, s.close_to_tray) == (None, None, None, False, False)
    assert s.expanded == ("a@x.com",)
    assert s.order == ("b@x.com",)


def test_toggle_expanded_is_immutable():
    base = cfg.AppSettings()
    opened = base.toggle_expanded("Me@X.com")
    assert opened.is_expanded("me@x.com") and not base.is_expanded("me@x.com")
    assert not opened.toggle_expanded("me@x.com").is_expanded("me@x.com")


def test_save_failure_returns_false(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    assert cfg.save(cfg.AppSettings(), blocker / "sub" / "s.json") is False


# ---------- ordering ----------

def test_ordered_emails_keeps_saved_order_and_appends_new():
    assert cfg.ordered_emails(["a", "b", "c", "d"], ("c", "gone", "a")) == ["c", "a", "b", "d"]


@pytest.mark.parametrize("where,expected", [
    ("top", ("c", "a", "b")), ("up", ("a", "c", "b")), ("down", ("a", "b", "c")), ("noop", ("a", "b", "c")),
])
def test_move(where, expected):
    assert cfg.move(["a", "b", "c"], (), "c", where) == expected


def test_move_unknown_account_keeps_order():
    assert cfg.move(["a", "b"], (), "zzz", "top") == ("a", "b")


# ---------- monitors / placement ----------

def test_rightmost_and_leftmost():
    assert mon.rightmost((LEFT, RIGHT)) == RIGHT
    assert mon.leftmost((RIGHT, LEFT)) == LEFT
    assert mon.rightmost(()) is None
    assert mon.virtual_bounds((LEFT, RIGHT)) == (0, 0, 5120, 1392)


def test_opens_bottom_right_of_right_monitor_by_default():
    geo = initial_geometry((LEFT, RIGHT), 400, 700, None, None, 1.0)
    assert geo.x == 5120 - 400 - 24 and geo.y == 1392 - 700 - 24 - 48
    assert RIGHT.contains(geo.x, geo.y)


def test_saved_position_on_right_monitor_is_kept():
    geo = initial_geometry((LEFT, RIGHT), 400, 700, 3000, 100, 1.0)
    assert (geo.x, geo.y) == (3000, 100)


def test_saved_position_on_left_monitor_moves_to_right():
    geo = initial_geometry((LEFT, RIGHT), 400, 700, 2136, 514, 1.0)
    assert RIGHT.contains(geo.x, geo.y)


def test_tall_window_is_clamped_to_monitor():
    geo = initial_geometry((LEFT, RIGHT), 400, 5000, None, None, 1.0)
    assert geo.height <= RIGHT.height and geo.y >= RIGHT.top


def test_single_monitor_and_no_monitor():
    assert LEFT.contains(*(lambda g: (g.x, g.y))(initial_geometry((LEFT,), 400, 600, None, None, 1.0)))
    assert initial_geometry((), 400, 600, None, None, 1.0) == Geometry(400, 600, 24, 24)


def test_parse_geometry():
    assert parse_geometry("416x893+2136+514") == Geometry(416, 893, 2136, 514)
    assert parse_geometry("416x893+-10+5") == Geometry(416, 893, -10, 5)
    assert parse_geometry("garbage") is None


# ---------- tray ----------

def test_tray_icon_image_has_status_dot(tmp_path):
    img = tray.make_icon_image(tmp_path / "missing.png", "bad")
    assert img.size == (tray.ICON_SIZE, tray.ICON_SIZE)
    assert img.getpixel((tray.ICON_SIZE - 14, 14))[:3] == tray.STATUS_COLORS["bad"]


@pytest.mark.skipif(not tray.tray_available(), reason="pystray not installed")
def test_tray_menu_lists_accounts_and_sends_commands():
    commands: queue.Queue = queue.Queue()
    icon = tray.TrayIcon(Path("x.png"), commands)
    icon.state = tray.TrayState(accounts=(tray.TrayAccount(2, "personal", True), tray.TrayAccount(3, "work", False)))
    items = icon._menu_items()
    texts = [getattr(i, "text", "") for i in items]
    assert "Switch to work" in texts and "Quit" in texts
    switch = next(i for i in items if getattr(i, "text", "") == "Switch to work")
    switch(None)
    assert commands.get_nowait() == ("switch", 3)


def test_window_never_reaches_past_work_area():
    from window_manager import FRAME_ALLOWANCE, max_client_height
    geo = initial_geometry((LEFT, RIGHT), 400, 1341, None, None, 1.0)
    assert geo.height == max_client_height(RIGHT, 1.0)
    assert geo.y + geo.height + FRAME_ALLOWANCE <= RIGHT.bottom


# ---------- maximize = full-height strip in place ----------

def test_maximize_keeps_position_and_width_and_fills_height():
    from window_manager import FrameMetrics, dock_geometry
    current = Geometry(400, 900, 4696, 300)
    geo = dock_geometry(RIGHT, current, FrameMetrics(inset_left=7, inset_bottom=7, nonclient_h=46))
    assert (geo.x, geo.width, geo.y) == (4696, 400, 0)        # same side, same spot, same width
    assert geo.y + geo.height + 46 - 7 == RIGHT.bottom         # visible bottom touches the taskbar


def test_maximize_pulls_window_back_inside_its_monitor():
    from window_manager import FrameMetrics, dock_geometry
    frame = FrameMetrics(7, 7, 46)
    assert dock_geometry(RIGHT, Geometry(400, 900, 5000, 100), frame).x == 5120 - 400 - 7
    assert dock_geometry(LEFT, Geometry(400, 900, -300, 100), frame).x == -7


# ---------- popup menu placement ----------

def test_popup_stays_on_right_monitor():
    x, y = mon.place_popup((LEFT, RIGHT), 5000, 500, 184, 200)
    assert RIGHT.contains(x, y) and x + 184 <= RIGHT.right       # was pulled onto the left monitor before
    assert (x, y) == (5120 - 184 - 8, 500)


def test_popup_untouched_when_it_fits():
    assert mon.place_popup((LEFT, RIGHT), 4700, 300, 184, 200) == (4700, 300)


def test_popup_opens_upward_near_bottom():
    x, y = mon.place_popup((LEFT, RIGHT), 4700, 1300, 184, 300, anchor_top=1256)
    assert y == 1256 - 300 and RIGHT.contains(x, y)


def test_popup_on_left_monitor_and_no_monitors():
    assert LEFT.contains(*mon.place_popup((LEFT, RIGHT), 2500, 100, 184, 200))
    assert mon.place_popup((), 10, 20, 100, 100) == (10, 20)


# ---------- second windows stay on the main window's monitor ----------

MAIN_ON_RIGHT = (2560 + 24, 300, 416, 720)       # main window at the left edge of the right monitor
MAIN_FAR_RIGHT = (5120 - 440, 300, 416, 720)     # ...and at its right edge
MAIN_ON_LEFT = (1900, 300, 416, 720)


def test_monitor_of_uses_the_window_centre():
    assert mon.monitor_of((LEFT, RIGHT), MAIN_ON_RIGHT) == RIGHT
    assert mon.monitor_of((LEFT, RIGHT), MAIN_ON_LEFT) == LEFT
    assert mon.monitor_of((LEFT, RIGHT), (2400, 300, 416, 720)) == RIGHT      # straddling: where most of it is
    assert mon.monitor_of((), MAIN_ON_RIGHT) is None


@pytest.mark.parametrize("anchor,screen", [(MAIN_ON_RIGHT, RIGHT), (MAIN_FAR_RIGHT, RIGHT), (MAIN_ON_LEFT, LEFT),
                                           ((24, 300, 416, 720), LEFT), ((2560 - 430, 300, 416, 720), LEFT)])
def test_settings_open_beside_the_window_on_the_same_monitor(anchor, screen):
    width, height = 680, 600
    x, y = mon.place_beside((LEFT, RIGHT), anchor, width, height)
    assert screen.left <= x and x + width <= screen.right and screen.top <= y and y + height <= screen.bottom
    ax, _ay, aw, _ah = anchor
    assert x >= ax + aw or x + width <= ax                    # beside the window, not on top of it


def test_beside_prefers_the_right_then_the_left_then_overlaps():
    assert mon.place_beside((LEFT, RIGHT), MAIN_ON_RIGHT, 680, 600) == (2584 + 416 + 12, 300)
    assert mon.place_beside((LEFT, RIGHT), MAIN_FAR_RIGHT, 680, 600)[0] == 5120 - 440 - 12 - 680
    small = mon.Monitor(0, 0, 900, 700)
    x, y = mon.place_beside((small,), (200, 100, 416, 500), 680, 600)
    assert 8 <= x and x + 680 <= 900 - 8 and y + 600 <= 700 - 8     # no room on either side: stays on screen
    assert mon.place_beside((), (10, 20, 400, 300), 680, 600) == (422, 20)


def test_dialogs_and_the_dashboard_stay_on_the_window_monitor():
    x, y = mon.place_over((LEFT, RIGHT), MAIN_ON_RIGHT, 520, 260, drop=80)
    assert x >= RIGHT.left + 8 and y == 380                   # would hang over onto the left monitor: pushed in
    x, _y = mon.place_over((LEFT, RIGHT), MAIN_FAR_RIGHT, 520, 260, drop=80)
    assert x + 520 <= RIGHT.right - 8
    assert mon.place_over((), (100, 50, 400, 300), 200, 100, drop=10) == (200, 60)
    x, y = mon.place_centered((LEFT, RIGHT), MAIN_ON_LEFT, 1196, 800)
    assert LEFT.contains(x, y) and LEFT.contains(x + 1195, y + 799)
    x, y = mon.place_centered((LEFT, RIGHT), MAIN_ON_RIGHT, 1196, 800)
    assert RIGHT.contains(x, y) and RIGHT.contains(x + 1195, y + 799)
    assert mon.place_centered((), MAIN_ON_RIGHT, 1196, 800) is None
    tiny = mon.Monitor(0, 0, 1000, 600)
    assert mon.place_centered((tiny,), (0, 0, 400, 300), 1196, 800) == (8, 8)      # too big: top-left stays visible


def test_bubble_spot_follows_the_window_and_survives_an_unplugged_monitor():
    import ui_bubble
    assert ui_bubble.start_position(64, 1.0, (4000, 200), MAIN_ON_RIGHT, (LEFT, RIGHT)) == (4000, 200)
    assert ui_bubble.start_position(64, 1.0, (4000, 200), MAIN_ON_LEFT, (LEFT,)) == (2560 - 64 - 36, 120)
    assert ui_bubble.start_position(64, 1.0, (None, None), MAIN_ON_LEFT, (LEFT, RIGHT)) == (2560 - 64 - 36, 120)
    assert ui_bubble.start_position(64, 1.0, (None, None), MAIN_ON_RIGHT, (LEFT, RIGHT)) == (5120 - 64 - 36, 120)
    assert ui_bubble.default_position(64, 1.0, None, (LEFT, RIGHT)) == (5120 - 64 - 36, 120)
    assert ui_bubble.default_position(64, 1.0, None, ()) == (80, 80)
    assert mon.on_any((LEFT, RIGHT), 2500, 100, 64, 64) is False             # across the gap between monitors
