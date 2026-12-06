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
