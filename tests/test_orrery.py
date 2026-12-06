"""
The Orrery look: its stylesheet, the sidebar switch, and the live orrery scene on the home page.
Like test_ui.py, these can't judge taste; they catch what silently breaks a theme (an unfilled f-string,
a blank line that ends the <style> block, unreadable text) and check the scene tells the truth.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import orrery  # noqa: E402
import ui  # noqa: E402
from test_ui import ratio  # noqa: E402


# ---------------------------------------------------------------- stylesheet
@pytest.mark.parametrize("m", ["light", "dark"])
def test_theme_css_is_one_unbroken_block(m):
    c = orrery.theme_css(m)
    assert "\n\n" not in c and "{p[" not in c and "{{" not in c and "}}" not in c
    assert c.count("{") == c.count("}")
    for needle in ("Cormorant Garamond", "Cinzel", "orr-spin", "orr-orb", "prefers-reduced-motion", ".ix-hello-big"):
        assert needle in c


def test_theme_css_takes_its_colours_from_the_one_palette():
    assert ui.PALETTE["dark"]["card_border"] in orrery.theme_css("dark")
    assert ui.PALETTE["light"]["card_border"] in orrery.theme_css("light")
    assert orrery.theme_css("whatever") == orrery.theme_css("dark")


def test_scene_text_is_readable_on_its_night_sky():
    for colr in (orrery.INK, orrery.DIM, orrery.RING):
        assert ratio(colr, orrery.SKY) >= 4.5
    assert ratio(orrery.SKY, orrery.UP) >= 4.5         # today's number printed on the sun


def test_the_scene_sky_is_the_app_background():
    import tomllib
    theme = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())["theme"]
    assert orrery.SKY == theme["dark"]["backgroundColor"] == ui.PALETTE["dark"]["bg"]


# ---------------------------------------------------------------- switch + ui.apply
def run_apply(state):
    st = MagicMock()
    st.context.theme.type = "dark"
    st.session_state = state
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    try:
        ui.apply()
    finally:
        sys.modules["streamlit"] = saved
    return st.markdown.call_args_list[0].args[0]


@pytest.mark.parametrize("state", [{}, {orrery.KEY: False}])
def test_the_theme_is_always_on_and_the_switch_only_hides_the_scene(state):
    sheet = run_apply(state)
    assert sheet.startswith("<style>\n@import url(")              # @import only works as the first rule
    assert ui.css("dark") in sheet and orrery.theme_css("dark") in sheet
    assert sheet.index(ui.css("dark")) < sheet.index(orrery.theme_css("dark"))   # type touches come last


def test_scene_shows_by_default_and_hides_when_switched_off():
    st = MagicMock()
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    try:
        st.session_state = {}
        assert orrery.is_on() is True
        st.session_state = {orrery.KEY: False}
        assert orrery.is_on() is False
        st.session_state = MagicMock()
        st.session_state.get.side_effect = RuntimeError("no session")
        assert orrery.is_on() is False
    finally:
        sys.modules["streamlit"] = saved


def test_the_switch_is_in_app_py_before_the_pages_run():
    app = (ROOT / "app.py").read_text()
    assert "orrery.switch()" in app and app.index("orrery.switch()") < app.index(".run()")


# ---------------------------------------------------------------- what the planets mean
Q = {"SCHD": {"c": 27.45, "dp": -0.38}, "VOO": {"c": 612.3, "dp": 0.92}, "QQQM": {"c": 248.1, "dp": 1.64}, "NVDA": {"c": 182.4, "dp": 2.1}}
W = {"SCHD": 42.0, "VOO": 33.5, "QQQM": 24.5}


def test_holdings_become_planets_biggest_first_with_impact_like_contributions():
    planets, real = orrery.bodies(W, Q, ["SCHD", "VOO", "QQQM", "NVDA"])
    assert real and [p["symbol"] for p in planets] == ["SCHD", "VOO", "QQQM"]      # extras aren't holdings
    imp = {p["symbol"]: p["impact"] for p in planets}
    assert imp["QQQM"] == pytest.approx(24.5 * 1.64 / 100) and imp["SCHD"] == pytest.approx(-42 * 0.38 / 100)
    assert sum(imp.values()) == pytest.approx((42 * -0.38 + 33.5 * 0.92 + 24.5 * 1.64) / 100)   # = the portfolio's move


def test_unpriced_holdings_are_left_out_of_today_and_rebased():
    planets, _ = orrery.bodies(W, {"SCHD": {"c": 1, "dp": -1.0}, "VOO": None, "QQQM": {"c": 0, "dp": 5}}, [])
    by = {p["symbol"]: p for p in planets}
    assert by["VOO"]["move"] is None and by["QQQM"]["move"] is None                # no quote / no price
    assert by["SCHD"]["impact"] == pytest.approx(-1.0)                             # 100% of the priced part


def test_locked_shows_the_watchlist_at_equal_sizes_and_no_holdings_info():
    planets, real = orrery.bodies({}, Q, ["AAPL", "MSFT", "VOO", "VOO"])
    assert not real and [p["symbol"] for p in planets] == ["AAPL", "MSFT", "VOO"]
    assert {p["share"] for p in planets} == {100 / 3} and all(p["impact"] is None for p in planets)
    html = orrery.scene(planets, real)
    assert "WATCHLIST AVERAGE TODAY" in html and "of your portfolio" not in html and "% of portfolio" not in html


def test_bigger_moves_orbit_faster_and_missing_quotes_hold_still():
    assert orrery.orbit_seconds(1.64) < orrery.orbit_seconds(0.92) < orrery.orbit_seconds(0.1)
    assert orrery.orbit_seconds(-1.0) == orrery.orbit_seconds(1.0)
    assert 14 <= orrery.orbit_seconds(50) and orrery.orbit_seconds(0) <= 300 and orrery.orbit_seconds(None) is None


# ---------------------------------------------------------------- the scene's HTML
def test_scene_is_safe_for_markdown_and_tells_the_story():
    html = orrery.scene(*orrery.bodies(W, Q, []))
    assert "\n" not in html and "<style" not in html and "$" not in html and "<script" not in html
    for s in ("SCHD", "VOO", "QQQM", "+0.55%", "Biggest help · QQQM +0.40 pp", "Biggest drag · SCHD −0.16 pp", "orbiting backward"):
        assert s in html, s
    sun = 'style="transform-origin:600px 210px'                                    # orbits turn around the sun
    assert html.count('orr-orb orr-rev" ' + sun) == 1                              # only SCHD orbits backward
    assert html.count('class="orr-orb') == 6                                       # 3 orbits + 3 upright labels
    assert 'role="img"' in html and "aria-label=" in html


def test_scene_escapes_symbols_and_caps_the_planets():
    w = {f"T{i}": 10 - i for i in range(9)} | {"<b>": 0.5}
    q = {s: {"c": 1, "dp": 1} for s in w}
    html = orrery.scene(*orrery.bodies(w, q, []))
    assert "+4 more not drawn" in html and html.count('style="transform-origin:600px 210px') == orrery.MAX_BODIES
    assert "<b>" not in html


def test_no_quotes_at_all_still_draws_a_calm_orrery():
    html = orrery.scene(*orrery.bodies(W, {}, []))
    assert "orr-orb" not in html and "—" in html and "Biggest help" not in html


# ---------------------------------------------------------------- since-purchase view
G = {"SCHD": 6.2, "VOO": 14.8, "QQQM": 19.3}


def test_since_view_puts_bigger_growth_farther_out():
    assert orrery.since_radius(19.3, 19.3) == 186 and orrery.since_radius(0, 19.3) == 80 == orrery.since_radius(-4, 19.3)
    assert orrery.since_radius(6.2, 19.3) < orrery.since_radius(14.8, 19.3) < orrery.since_radius(19.3, 19.3)
    assert orrery.since_radius(None, 19.3) == 80


def test_since_summary_is_the_share_weighted_gain():
    planets, real = orrery.bodies(W, Q, [], G)
    sm = orrery.summary(planets, real, "Since purchase")
    assert sm["value"] == pytest.approx((42 * 6.2 + 33.5 * 14.8 + 24.5 * 19.3) / 100)
    assert sm["best"] == ("QQQM", 19.3) and sm["worst"] == ("SCHD", 6.2)
    html = orrery.scene(planets, real, "Since purchase")
    for s in ("SINCE PURCHASE (WEIGHTED)", "+12.3%", "Grown most · QQQM +19.3%", "Farther out = grown more", "+6.2% since purchase"):
        assert s in html, s
    assert 'orr-orb orr-rev" style="transform-origin:600px' not in html                # every gain is positive: nothing backward


def test_since_view_needs_your_holdings():
    planets, real = orrery.bodies({}, Q, ["AAPL", "VOO"])
    assert orrery.scene(planets, real, "Since purchase") == orrery.scene(planets, real, "Today")


# ---------------------------------------------------------------- clicking
def test_interactive_scene_makes_every_planet_and_name_a_button():
    planets, real = orrery.bodies(W, Q, [], G)
    html = orrery.scene(planets, real, interactive=True)
    for s in W:
        assert html.count(f'data-sym="{s}"') == 2                                  # the planet and its legend row
    assert html.count('tabindex="0"') == 6 and html.count('role="button"') == 6
    assert "Click a planet or a name for details" in html
    assert "data-sym" not in orrery.scene(planets, real)                           # the plain version stays inert


def test_picked_planet_is_ringed_and_its_name_highlighted():
    planets, real = orrery.bodies(W, Q, [], G)
    plain, picked = orrery.scene(planets, real, interactive=True), orrery.scene(planets, real, picked="VOO", interactive=True)
    assert picked.count('stroke-dasharray="4 4"') == 1 and plain.count('stroke-dasharray="4 4"') == 0
    assert 'opacity="0.14"' in picked and 'opacity="0.14"' not in plain


def test_symbols_are_escaped_inside_button_attributes():
    html = orrery.scene(*orrery.bodies({'"><b>': 5.0}, {}, []), interactive=True)
    assert '"><b>' not in html and "&quot;&gt;&lt;b&gt;" in html


def test_next_pick_opens_switches_closes_and_ignores_repeats():
    assert orrery.next_pick(None, {"sym": "VOO", "n": "1"}, None) == ("VOO", "1")
    assert orrery.next_pick("VOO", {"sym": "QQQM", "n": "2"}, "1") == ("QQQM", "2")
    assert orrery.next_pick("QQQM", {"sym": "QQQM", "n": "3"}, "2") == (None, "3")      # click it again: close
    assert orrery.next_pick("VOO", {"sym": "QQQM", "n": "2"}, "2") == ("VOO", "2")       # same click seen twice
    for junk in (None, "VOO", 5, {"n": "9"}, MagicMock()):
        assert orrery.next_pick("VOO", junk, "2") == ("VOO", "2")


def test_details_show_holdings_info_only_when_unlocked():
    planets, real = orrery.bodies(W, Q, [], G)
    d = orrery.details("QQQM", planets, Q, {"QQQM": "Invesco NASDAQ 100"}, real)
    assert d["price"] == 248.1 and d["move"] == 1.64 and d["share"] == 24.5 and d["gain"] == 19.3
    assert d["impact"] == pytest.approx(24.5 * 1.64 / 100) and d["name"] == "Invesco NASDAQ 100"
    lp, lr = orrery.bodies({}, Q, ["VOO"])
    ld = orrery.details("VOO", lp, Q, {}, lr)
    assert ld["share"] is None and ld["impact"] is None and ld["gain"] is None and ld["price"] == 612.3
    assert orrery.details("NOPE", planets, Q, {}, real) is None


def test_component_page_is_self_contained():
    h = orrery.component_html()
    assert "__" not in h.replace("__proto__", "") and "<script src" not in h
    assert "orr-spin" in h and "animation-play-state: paused" in h and "streamlit:componentReady" in h
    assert "setComponentValue" in h and "keydown" in h                              # mouse and keyboard


# ---------------------------------------------------------------- on the page
def run_show(value=None, state=None, weights=W, comp_error=False):
    st = MagicMock()
    st.session_state = {} if state is None else state
    st.segmented_control.return_value = "Today"
    comp = MagicMock(return_value=value, side_effect=RuntimeError("no component") if comp_error else None)
    st.components.v1.declare_component.return_value = comp
    def cols(spec):
        out = [MagicMock() for _ in range(spec if isinstance(spec, int) else len(spec))]
        for c in out:
            c.button.return_value = False                                          # real buttons are False until clicked
        return out
    st.columns.side_effect = cols
    st.button.return_value = False
    st.pills.return_value = None
    st.rerun.side_effect = RuntimeError("rerun")
    orrery._COMPONENT = None
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    try:
        try:
            orrery.show(weights, Q, ["SCHD", "VOO", "QQQM"], G, {"VOO": "Vanguard S&P 500"})
        except RuntimeError as e:
            assert str(e) == "rerun"
    finally:
        sys.modules["streamlit"] = saved
    return st, comp


def test_a_click_is_remembered_and_the_page_redraws_once():
    state = {}
    st, comp = run_show({"sym": "VOO", "n": "a"}, state)
    assert state["orrery_pick"] == "VOO" and state["orrery_seen"] == "a" and st.rerun.called
    html = comp.call_args.kwargs["html"]
    assert 'data-sym="VOO"' in html and comp.call_args.kwargs["key"] == "orrery_comp"


def test_the_picked_planet_gets_its_card_with_a_deep_dive_button():
    state = {"orrery_pick": "VOO", "orrery_seen": "a"}
    st, comp = run_show({"sym": "VOO", "n": "a"}, state)
    assert not st.rerun.called and "VOO" in str(st.markdown.call_args_list)
    assert any("Open VOO in Stock Deep-Dive" in str(c) for c in st.button.call_args_list)


def test_locked_has_no_view_switch_and_a_broken_component_falls_back_to_names():
    st, _ = run_show(weights={})
    assert not st.segmented_control.called
    st, _ = run_show(comp_error=True)
    assert st.pills.called and any('class="orr-scene"' in str(c) for c in st.markdown.call_args_list)
