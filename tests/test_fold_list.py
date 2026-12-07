"""The list on click, and the "In use now" card: program icons, emails, growing with the window."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import app_settings as cfg  # noqa: E402
import program_icons  # noqa: E402
from in_use import InUse  # noqa: E402
from ui_now import program_of  # noqa: E402

tk = pytest.importorskip("tkinter")

import test_antigravity as agt  # noqa: E402

make_app = agt.make_app


# ---------- program icons ----------

def test_program_exes_look_in_the_usual_install_folders():
    env = {"LOCALAPPDATA": "L:/Local", "PROGRAMFILES": "P:/Programs"}
    vscode = program_icons.program_exes("vscode", env)
    assert vscode == (Path("L:/Local/Programs/Microsoft VS Code/Code.exe"), Path("P:/Programs/Microsoft VS Code/Code.exe"))
    assert program_icons.program_exes("antigravity", env)[0] == Path("L:/Local/Programs/antigravity/Antigravity.exe")
    assert program_icons.program_exes("other", env) == ()


def test_a_missing_program_gets_a_drawn_stand_in(tmp_path, monkeypatch):
    assert program_icons.exe_icon(tmp_path / "missing.exe") is None
    monkeypatch.setattr(program_icons, "program_icon_source", lambda kind: None)
    img = program_icons.render_program_icon("antigravity", 40)
    assert img.size == (40, 40) and img.mode == "RGBA"
    assert img.getpixel((20, 2))[3] == 255 and img.getpixel((0, 0))[3] < 255     # rounded corners


def test_each_side_is_headed_by_its_program():
    claude = InUse("claude", "studio", "auto at 95%", None)
    gemini = InUse("gemini", "Design", "open", None)
    assert program_of(claude) == ("vscode", "VSCode") and program_of(gemini) == ("antigravity", "Antigravity")


def test_the_card_shows_program_then_account_then_status(make_app):
    app = agt.ag_app(make_app)
    text = agt.summary_text(app)
    assert text.startswith("IN USE NOW VSCode personal@example.com auto off")
    assert "Antigravity design@example.com PRO auto off" in text


# ---------- the list on click ----------

def fold_app(make_app, tmp_path, focused=False, **settings):
    (tmp_path / "settings.json").write_text(json.dumps({"view": "all", "fold_list": True, **settings}),
                                            encoding="utf-8")
    focus = {"now": focused}
    app = agt.ag_app(make_app)
    app._app_has_focus = lambda: focus["now"]
    app.focus = focus
    app._render()
    return app


def packed(widget):
    return widget.winfo_manager() == "pack"


def event(app, x=10, y=10, widget=None):
    return type("Event", (), {"x_root": x, "y_root": y, "widget": widget or app.summary})()


def click(app):
    app.focus["now"] = True
    app._on_gadget_press(event(app))
    app._on_gadget_release(event(app))


def leave_for_another_program(app):
    app.focus["now"] = False
    app._on_focus_out(None)


def test_the_setting_is_on_unless_turned_off():
    assert cfg.from_dict({}).fold_list is True
    assert cfg.from_dict({"fold_list": False}).fold_list is False


def test_the_window_opens_as_a_gadget(make_app, tmp_path):
    app = fold_app(make_app, tmp_path, focused=True)          # even with the focus: the first look is the card
    assert app.list_folded and app.root.overrideredirect()    # no title bar
    assert packed(app.summary) and not packed(app.header) and not packed(app.toolbar) and not packed(app.body)
    assert not app.errors


def test_a_click_on_the_gadget_opens_the_full_window(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    click(app)
    assert not app.list_folded and not app.root.overrideredirect()
    assert packed(app.header) and packed(app.toolbar) and packed(app.body)
    assert app.header.winfo_manager() == "pack" and app.root.pack_slaves().index(app.header) == 0   # on top


def test_dragging_the_gadget_moves_it_instead_of_opening_it(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    moved = []
    app.root.geometry = lambda spec=None: moved.append(spec) if spec else "400x300+0+0"
    app._on_gadget_press(event(app, 100, 100))
    app._on_gadget_motion(event(app, 102, 101))                 # a small wobble is still a click
    assert moved == []
    app._on_gadget_motion(event(app, 160, 130))
    app._on_gadget_release(event(app, 160, 130))
    assert app.list_folded and len(moved) == 1 and moved[0].startswith("+")
    del app.root.geometry


def test_the_cards_buttons_do_not_open_the_gadget(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    app.summary.gettags = lambda _tag: ("best",)                # the press is on Next
    app._on_gadget_press(event(app))
    app._on_gadget_release(event(app))
    assert app.list_folded
    del app.summary.gettags


def test_right_click_on_the_gadget_offers_open_hide_and_quit(make_app, tmp_path):
    from ui_widgets import PopupMenu
    app = fold_app(make_app, tmp_path)
    app._on_gadget_menu(event(app))
    menus = [w for w in app.root.winfo_children() if isinstance(w, PopupMenu)]
    assert [i.text for i in menus[-1].items] == ["Open FoX Usage Swap", "Hide to the tray", "Quit"]
    menus[-1].items[0].command()
    assert not app.list_folded
    for menu in menus:
        menu.destroy()


def test_the_full_window_stays_while_fox_has_the_focus(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    click(app)
    assert not app.list_folded and packed(app.toolbar) and packed(app.body)
    app._render()                                              # the minute's refresh keeps it open
    app._on_focus_out(None)                                    # focus moved to the search box or a menu
    app._fold_if_away()
    assert not app.list_folded


def test_clicking_another_program_turns_it_back_into_the_gadget(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    click(app)
    leave_for_another_program(app)
    assert not app.list_folded and app.fold_job is not None    # looks where the focus went first
    app._fold_if_away()
    assert app.list_folded and app.root.overrideredirect()
    click(app)
    assert not app.list_folded


def test_the_list_stays_while_a_card_is_dragged(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    click(app)
    app.drag = {"number": 2}
    leave_for_another_program(app)
    app._fold_if_away()
    assert not app.list_folded and app.fold_job is not None    # looks again after the drag
    app.drag = None
    app._fold_if_away()
    assert app.list_folded


def test_a_refresh_folds_the_list_once_fox_lost_the_focus(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    click(app)
    app.focus["now"] = False                                    # no FocusOut seen (e.g. from a menu)
    app._render()
    assert app.list_folded


def test_turning_the_setting_off_shows_the_list_again(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    assert app.list_folded
    app.apply_setting("fold_list", False)
    assert not app.list_folded and packed(app.toolbar) and app.settings.fold_list is False


def test_without_gemini_the_list_never_folds(make_app, tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"view": "all", "fold_list": True}), encoding="utf-8")
    app = make_app()
    app._app_has_focus = lambda: False
    app._render()
    assert not app.list_folded and packed(app.toolbar)


def test_the_folded_height_is_not_remembered(make_app, tmp_path):
    from window_manager import Geometry
    app = fold_app(make_app, tmp_path)
    app.settings = app.settings.with_changes(height=700)
    app._on_normal_geometry(Geometry(400, 330, 10, 20))
    assert (app.settings.height, app.settings.x, app.settings.y) == (700, 10, 20)


def test_ctrl_f_opens_the_list_for_the_search(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    app._focus_search()
    assert not app.list_folded and packed(app.toolbar)


# ---------- the card grows with the window ----------

def summary_height(app):
    app.chrome_keys.pop("summary", None)
    app._draw_summary()
    return int(app.summary.cget("height"))


def test_a_wider_window_draws_a_bigger_card(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    app.wm.max_height = lambda: 5000
    normal = summary_height(app)
    app._view_width = lambda: int(app.win_w * 1.5)
    assert app._card_scale() == pytest.approx(1.5)
    app.win_w = 401                                               # an odd width rounds a pixel short
    app._view_width = lambda: int(401 * 1.5)
    assert app._card_scale() == pytest.approx(1.5)
    app.win_w = 400
    app._view_width = lambda: 600
    assert summary_height(app) > normal * 1.4 and not app.errors
    app._view_width = lambda: app.win_w * 10
    assert app._card_scale() == pytest.approx(2.5)                # no bigger than this


def test_the_card_never_grows_taller_than_the_screen(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    app._view_width = lambda: app.win_w * 2
    app.wm.max_height = lambda: 300                   # room for less than the normal card
    assert app._card_scale() == 1.0


def test_with_the_list_on_click_it_stays_one_column(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    app._on_body_resize(type("Event", (), {"width": app.card_w * 3})())
    assert app.columns == 1


def test_long_emails_shrink_then_lose_the_middle_of_the_name(make_app):
    from ui_now import fit_email
    app = agt.ag_app(make_app)
    f = app.fonts
    email = "a.really.long.account.name.for.testing@example.com"
    assert fit_email((f.small, f.tiny), "me@example.com", 400) == (f.small, "me@example.com")
    font, shown = fit_email((f.small, f.tiny), email, f.small.measure(email) - 2)
    assert font is f.tiny and shown == email                    # smaller type before any cut
    font, shown = fit_email((f.small, f.tiny), email, 120)
    assert font is f.tiny and shown.endswith("@example.com") and "…" in shown and f.tiny.measure(shown) <= 120
    assert shown.startswith("a.re")


def test_resizing_the_window_redraws_the_card_even_when_folded(make_app, tmp_path):
    app = fold_app(make_app, tmp_path)
    app.wm.max_height = lambda: 5000
    before = int(app.summary.cget("height"))
    app._view_width = lambda: int(app.win_w * 1.5)
    app._on_window_resize(type("Event", (), {"widget": app.root, "width": int(app.win_w * 1.5)})())
    assert app.list_folded and int(app.summary.cget("height")) > before * 1.4 and not app.errors
