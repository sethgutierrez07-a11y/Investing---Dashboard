"""
The Orrery look: a brass-and-night theme layer, plus an animated orrery of your holdings for the home page.

How it fits in:
  * ui.apply() adds theme_css() on top of the normal stylesheet when the look is on (every page).
  * The switch lives in the sidebar (app.py), so turning it off brings back the classic look instantly.
  * scene() draws the orrery: one planet per holding, sized by its share of your portfolio, orbiting
    faster the more it moved today, and backward when it is down. Pure: plain numbers in, HTML out.

Privacy: the scene uses percentages only, never dollar amounts. While the account is locked it shows
your watchlist with equal-sized planets, so nothing about your real holdings is revealed.
Streamlit is imported inside functions so tests can swap it out.
"""

from __future__ import annotations

import math
from html import escape

KEY = "orrery_look"          # session-state key of the sidebar switch
MAX_BODIES = 6               # planets drawn; the rest are summarised as "+N more"

FONTS = ("@import url('https://fonts.googleapis.com/css2?family=Cinzel:wght@400;600"
         "&family=Cormorant+Garamond:ital,wght@0,500;0,600;1,500&display=swap');")

PALETTE = {
    "dark": {
        "bg": "#0c0a07", "sidebar": "#120e09", "text": "#f2e8d5", "muted": "#b9ab92", "brass": "#d4a85a",
        "brass2": "#e9c46a", "border": "rgba(212,168,90,.26)", "panel": "rgba(212,168,90,.05)",
        "input": "#15110b", "glow": "rgba(212,168,90,.22)", "stars": True,
    },
    "light": {
        "bg": "#f7f3ea", "sidebar": "#efe8d8", "text": "#1c1a16", "muted": "#5e594e", "brass": "#7a5a1c",
        "brass2": "#a8823c", "border": "rgba(122,90,28,.28)", "panel": "#fffdf8",
        "input": "#fffdf8", "glow": "rgba(168,130,60,.16)", "stars": False,
    },
}

# Colours inside the scene (it keeps its own night-sky backdrop in both light and dark mode).
SKY, RING, INK, DIM = "#0c0a07", "#d4a85a", "#f2e8d5", "#b9ab92"
UP, DOWN, FLAT = "#e9c46a", "#7aa6d6", "#e9e2cf"


def is_on() -> bool:
    """Whether the viewer has the Orrery look switched on (on by default; off if Streamlit can't say)."""
    try:
        import streamlit as st
        return bool(st.session_state.get(KEY, True))
    except Exception:
        return False


def switch() -> None:
    """The sidebar switch. Called once from app.py so it shows on every page."""
    import streamlit as st
    with st.sidebar:
        st.toggle("Orrery look", key=KEY, value=True,
                  help="Brass-and-night theme with a live orrery of your holdings. Turn off for the classic look.")


def theme_css(m: str = "dark") -> str:
    """Overrides for one mode, appended after ui.css(). No blank lines: Markdown ends an HTML block at one."""
    p = PALETTE["light" if m == "light" else "dark"]
    stars = ("radial-gradient(rgba(242,232,213,.30) 1px, transparent 1.6px), radial-gradient(rgba(242,232,213,.18) 1px, transparent 1.6px),"
             if p["stars"] else "")
    star_size = "97px 97px, 151px 151px," if p["stars"] else ""
    rules = f"""
[data-testid="stApp"] {{ background-color: {p['bg']}; color: {p['text']}; background-image: {stars} radial-gradient(1000px 500px at 50% -12%, {p['glow']}, transparent 64%); background-size: {star_size} auto; background-position: 0 0, 40px 60px, 0 0; background-attachment: fixed; }}
[data-testid="stSidebar"] {{ background-color: {p['sidebar']}; background-image: none; border-right: 1px solid {p['border']}; }}
[data-testid="stMainBlockContainer"] h1, [data-testid="stMainBlockContainer"] h2, [data-testid="stMainBlockContainer"] h3 {{ font-family: 'Cormorant Garamond', Georgia, serif; font-weight: 600; letter-spacing: 0; }}
[data-testid="stMainBlockContainer"] h1 {{ font-size: 3rem; }}
[data-testid="stMainBlockContainer"] h1::after {{ background: linear-gradient(90deg, {p['brass']}, {p['brass2']}); box-shadow: 0 0 16px {p['glow']}; }}
[data-testid="stMetricValue"] {{ font-family: 'Cormorant Garamond', Georgia, serif; font-weight: 600; font-size: 2.4rem; letter-spacing: 0; }}
[data-testid="stMetricLabel"] p {{ color: {p['muted']}; opacity: 1; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ border-color: {p['border']}; }}
[data-testid="stVerticalBlockBorderWrapper"]:is(:has([data-testid="stMetric"]), :has(.ix-tile-note)):not(:has([data-testid="stVerticalBlockBorderWrapper"])) {{ background: {p['panel']}; border-color: {p['border']}; box-shadow: none; }}
[data-testid="stVerticalBlockBorderWrapper"]:is(:has([data-testid="stMetric"]), :has(.ix-tile-note)):not(:has([data-testid="stVerticalBlockBorderWrapper"])):hover {{ border-color: {p['brass']}; box-shadow: 0 0 0 1px {p['brass']}, 0 8px 28px -12px {p['glow']}; }}
[data-testid="stMarkdownContainer"] a {{ color: {p['brass']}; }}
[data-baseweb="tab-highlight"] {{ background-color: {p['brass']}; box-shadow: 0 0 12px {p['glow']}; }}
[data-testid="stBaseButton-primary"] {{ background-color: {p['brass']}; border-color: {p['brass']}; color: {p['bg']}; }}
[data-testid^="stBaseButton"]:hover {{ border-color: {p['brass']}; box-shadow: 0 0 0 1px {p['brass']}, 0 6px 22px -10px {p['glow']}; }}
[data-baseweb="input"] > div, [data-baseweb="select"] > div, [data-baseweb="textarea"] {{ background-color: {p['input']}; border-color: {p['border']}; }}
[data-testid="stMainBlockContainer"] hr {{ background: linear-gradient(90deg, transparent, {p['brass']}, transparent); opacity: .5; }}
.ix-eyebrow, .ix-label, .ix-hello-small {{ color: {p['brass']}; font-family: 'Cinzel', Georgia, serif; }}
.ix-chip {{ border-color: {p['border']}; background: {p['panel']}; }}
.ix-tile-note {{ color: {p['muted']}; }}
.ix-tip {{ font-family: 'Cormorant Garamond', Georgia, serif; font-size: 1.3rem; }}
.ix-hello {{ background: {p['bg']}; }}
.ix-hello-big {{ font-family: 'Cormorant Garamond', Georgia, serif; color: {p['text']}; }}
.ix-hello-rule {{ background: linear-gradient(90deg, {p['brass']}, {p['brass2']}); }}
.orr-scene {{ border: 1px solid {p['border']}; border-radius: 14px; overflow: hidden; margin: .4rem 0 1.2rem 0; background: {SKY}; }}
.orr-orb {{ animation: orr-spin linear infinite; }}
.orr-rev {{ animation-direction: reverse; }}
.orr-tw {{ animation: orr-tw 3.5s ease-in-out infinite; }}
@keyframes orr-spin {{ to {{ transform: rotate(360deg); }} }}
@keyframes orr-tw {{ 50% {{ opacity: .15; }} }}
@media (prefers-reduced-motion: reduce) {{ .orr-orb, .orr-tw {{ animation: none; }} }}
"""
    return "\n".join(line for line in rules.splitlines() if line.strip())


# ---------------------------------------------------------------- the scene
def _num(v):
    try:
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def bodies(weights: dict[str, float], quotes: dict, tickers: list[str]) -> tuple[list[dict], bool]:
    """Planets to draw, and whether they are your real holdings.

    With weights (account unlocked): one planet per holding; share = % of invested value; impact is
    re-based to the priced holdings, the same way holdings_lib.contributions() does it.
    Without weights (locked or not connected): the watchlist, all the same size, no impact.
    """
    def move(sym):
        q = quotes.get(sym) or {}
        return _num(q.get("dp")) if q.get("c") else None

    if weights:
        out = [{"symbol": s, "share": float(w), "move": move(s)} for s, w in weights.items() if _num(w)]
        priced = sum(b["share"] for b in out if b["move"] is not None)
        for b in out:
            b["impact"] = (b["share"] / priced * b["move"]) if (priced and b["move"] is not None) else None
        return sorted(out, key=lambda b: b["share"], reverse=True), True
    syms = list(dict.fromkeys(tickers))
    return [{"symbol": s, "share": 100 / len(syms), "move": move(s), "impact": None} for s in syms], False


def _sg(v, d=2):
    return "—" if v is None else ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.{d}f}"


def orbit_seconds(mv: float | None) -> float | None:
    """Bigger move, faster orbit. None (no quote) means the planet holds still."""
    if mv is None:
        return None
    return round(min(300.0, max(14.0, 90.0 / (0.25 + abs(mv)))), 1)


def _t(x, y, s, fill, size, fam="Cormorant Garamond, Georgia, serif", anchor="start", extra=""):
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{fill}" font-size="{size}" font-family="{fam}"{extra}>{s}</text>'


def scene(planets: list[dict], real: bool) -> str:
    """One-line HTML for the orrery. Safe for st.markdown: no <style>, no blank lines, no dollar signs."""
    shown = planets[:MAX_BODIES]
    more = len(planets) - len(shown)
    priced = [b for b in planets if b["move"] is not None]
    if real:
        today = sum(b["impact"] for b in priced if b["impact"] is not None) if priced else None
        today_label = "YOUR PORTFOLIO TODAY (EST.)"
        key = "impact"
    else:
        today = sum(b["move"] for b in priced) / len(priced) if priced else None
        today_label = "WATCHLIST AVERAGE TODAY"
        key = "move"
    ranked = [b for b in priced if b.get(key) is not None]
    best = max(ranked, key=lambda b: b[key]) if ranked else None
    worst = min(ranked, key=lambda b: b[key]) if ranked else None

    cx, cy = 600, 210
    o = [f'<rect width="1120" height="420" fill="{SKY}"></rect>']
    for i in range(70):  # fixed, evenly scattered stars (no randomness, so reruns don't flicker)
        x, y = (i * 389) % 1120, (i * 211) % 420
        o.append(f'<circle{" class=\"orr-tw\"" if i % 3 == 0 else ""} cx="{x}" cy="{y}" r="{0.7 + (i % 3) * 0.35:.2f}" fill="{INK}" style="animation-delay:{(i % 9) * 0.4:.1f}s"></circle>')
    for k in range(72):
        a = math.radians(k * 5)
        r1 = 197 if k % 6 else 189
        o.append(f'<line x1="{cx + r1 * math.sin(a):.1f}" y1="{cy - r1 * math.cos(a):.1f}" x2="{cx + 203 * math.sin(a):.1f}" y2="{cy - 203 * math.cos(a):.1f}" stroke="{RING}" stroke-width="1"></line>')
    o.append(f'<circle cx="{cx}" cy="{cy}" r="203" fill="none" stroke="{RING}" stroke-width="2"></circle>')

    n = len(shown)
    big = max((b["share"] for b in shown), default=1) or 1
    for i, b in enumerate(shown):
        r = 186 - i * ((186 - 80) / max(n - 1, 1)) if n > 1 else 140
        pr = 8 + 14 * math.sqrt(b["share"] / big)
        mv = b["move"]
        colr = UP if (mv or 0) > 0 else DOWN if (mv or 0) < 0 else FLAT
        secs = orbit_seconds(mv)
        start = (i * 137.5) % 360
        cls = f' class="orr-orb{" orr-rev" if (mv or 0) < 0 else ""}" style="transform-origin:{cx}px {cy}px;animation-duration:{secs}s"' if secs else ""
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{r:.0f}" fill="none" stroke="{RING}" stroke-width="1" stroke-dasharray="3 6" opacity="0.55"></circle>')
        px = round(cx + r)
        # The label turns back by the same amounts the planet turns, so it always reads upright.
        counter = (f' class="orr-orb{"" if (mv or 0) < 0 else " orr-rev"}" style="transform-origin:{px}px {cy}px;animation-duration:{secs}s"'
                   if secs else "")
        label = _t(px, f"{cy + pr + 16:.0f}", escape(b["symbol"]), INK, 13, "Cinzel, Georgia, serif", "middle")
        o.append(f'<g{cls}><g transform="rotate({start:.1f} {cx} {cy})"><line x1="{cx}" y1="{cy}" x2="{px}" y2="{cy}" stroke="{RING}" stroke-width="0.8" opacity="0.4"></line>'
                 f'<circle cx="{px}" cy="{cy}" r="{pr:.1f}" fill="{colr}" stroke="{RING}" stroke-width="2"></circle>'
                 f'<g transform="rotate({-start:.1f} {px} {cy})"><g{counter}>{label}</g></g></g></g>')

    o.append(f'<circle cx="{cx}" cy="{cy}" r="58" fill="{RING}" opacity="0.12"></circle><circle cx="{cx}" cy="{cy}" r="42" fill="{UP}"></circle>')
    o.append(_t(cx, cy + 7, _sg(today) + ("%" if today is not None else ""), SKY, 19, "Cinzel, Georgia, serif", "middle", ' font-weight="600"'))

    # legend (left)
    o.append(_t(36, 44, "YOUR HOLDINGS" if real else "YOUR WATCHLIST", RING, 12, "Cinzel, Georgia, serif", extra=' letter-spacing="3"'))
    for i, b in enumerate(shown):
        y = 76 + i * 44
        share = f"{b['share']:.1f}% · " if real else ""
        imp = f" · {_sg(b['impact'])} pp" if real and b["impact"] is not None else ""
        back = " · orbiting backward" if (b["move"] or 0) < 0 else ""
        o.append(_t(36, y, escape(b["symbol"]), INK, 19, extra=' font-weight="600"') + _t(36, y + 18, f"{share}{_sg(b['move'])}%{imp}{back}", DIM, 13))
    if more > 0:
        o.append(_t(36, 76 + n * 44, f"+{more} more not drawn", DIM, 13, extra=' font-style="italic"'))

    # today (right)
    o.append(_t(1084, 60, today_label, RING, 12, "Cinzel, Georgia, serif", "end", ' letter-spacing="2"'))
    o.append(_t(1084, 112, _sg(today) + ("%" if today is not None else ""), INK, 52, anchor="end", extra=' font-weight="600"'))
    if best is not None and worst is not None:
        unit = " pp" if real else "%"
        o.append(_t(1084, 160, f"Biggest help · {escape(best['symbol'])} {_sg(best[key])}{unit}", INK, 16, anchor="end"))
        o.append(_t(1084, 184, f"Biggest drag · {escape(worst['symbol'])} {_sg(worst[key])}{unit}", DIM, 16, anchor="end"))
    note = ("Planet size = share of your portfolio" if real else "Locked: equal sizes, so nothing about your holdings shows")
    o.append(_t(1084, 384, note, DIM, 13, anchor="end", extra=' font-style="italic"'))
    o.append(_t(1084, 402, "Speed = today's move · down today = orbiting backward", DIM, 13, anchor="end", extra=' font-style="italic"'))

    parts = [f"{escape(b['symbol'])} {_sg(b['move'])} percent today" + (f", {b['share']:.1f} percent of portfolio" if real else "") for b in shown]
    aria = f"Orrery of your {'holdings' if real else 'watchlist'}. {today_label.capitalize()}: {_sg(today)} percent. " + "; ".join(parts) + "."
    svg = (f'<svg viewBox="0 0 1120 420" width="100%" role="img" aria-label="{escape(aria)}" style="display:block">'
           + "".join(o) + "</svg>")
    return f'<div class="orr-scene">{svg}</div>'


def show(weights: dict[str, float], quotes: dict, tickers: list[str]) -> None:
    """Draw the orrery on the page (only call when is_on())."""
    import streamlit as st
    planets, real = bodies(weights, quotes, tickers)
    if planets:
        st.markdown(scene(planets, real), unsafe_allow_html=True)
