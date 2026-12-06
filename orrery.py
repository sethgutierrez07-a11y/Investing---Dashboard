"""
The Orrery look: the app's brass-and-night theme, plus an animated orrery of your holdings on the home page.

How it fits in:
  * The colours are the app's base theme: .streamlit/config.toml (Streamlit's own widgets, tables, tabs),
    ui.PALETTE (the CSS layer) and holdings_charts (every chart). That keeps everything matching.
  * theme_css() adds what those can't: the Cinzel and Cormorant type touches and the scene's animation.
    ui.apply() always includes it.
  * The sidebar switch (app.py) shows or hides the orrery on the home page.
  * scene() draws the orrery: one planet per holding, sized by its share of your portfolio.
      Today view: orbiting faster the more it moved today, and backward when it is down.
      Since-purchase view: the farther out, the more it has grown since you bought it.
    Pure: plain numbers in, HTML out.
  * show() puts it on the page as a small component (plain HTML, no build step, like the Ask box) so a
    click on a planet, or its name, reaches Python; a detail card with a Deep-Dive button opens below.
    Orbits pause while the pointer is over the scene, so moving planets are easy to click.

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

# Colours inside the scene (it keeps its own night-sky backdrop in both light and dark mode).
SKY, RING, INK, DIM = "#0c0a07", "#d4a85a", "#f2e8d5", "#b9ab92"
UP, DOWN, FLAT = "#e9c46a", "#7aa6d6", "#e9e2cf"


def is_on() -> bool:
    """Whether the orrery is shown on the home page (on by default; off if Streamlit can't say)."""
    try:
        import streamlit as st
        return bool(st.session_state.get(KEY, True))
    except Exception:
        return False


def switch() -> None:
    """The sidebar switch. Called once from app.py so it shows on every page."""
    import streamlit as st
    with st.sidebar:
        st.toggle("Show the orrery", key=KEY, value=True,
                  help="The live orrery of your holdings on the home page. The brass theme stays either way.")


def theme_css(m: str = "dark") -> str:
    """Type touches and the scene's animation, appended after ui.css(). Colours come from ui.PALETTE.
    No blank lines: Markdown ends an HTML block at one."""
    import ui
    p = ui.PALETTE["light" if m == "light" else "dark"]
    serif = "'Cormorant Garamond', Georgia, serif"
    rules = f"""
[data-testid="stMainBlockContainer"] h1, [data-testid="stMainBlockContainer"] h2, [data-testid="stMainBlockContainer"] h3 {{ font-family: {serif}; font-weight: 600; letter-spacing: 0; }}
[data-testid="stMainBlockContainer"] h1 {{ font-size: 3rem; }}
[data-testid="stMetricValue"] {{ font-family: {serif}; font-weight: 600; font-size: 2.4rem; letter-spacing: 0; }}
.ix-eyebrow, .ix-label, .ix-hello-small {{ font-family: 'Cinzel', Georgia, serif; }}
.ix-tip {{ font-family: {serif}; font-size: 1.3rem; }}
.ix-hello-big {{ font-family: {serif}; }}
.orr-scene {{ border: 1px solid {p['card_border']}; border-radius: 14px; overflow: hidden; margin: .4rem 0 1.2rem 0; background: {SKY}; }}
.orr-orb {{ animation: orr-spin linear infinite; }}
.orr-scene:hover .orr-orb {{ animation-play-state: paused; }}
.orr-rev {{ animation-direction: reverse; }}
.orr-tw {{ animation: orr-tw 3.5s ease-in-out infinite; }}
@keyframes orr-spin {{ to {{ transform: rotate(360deg); }} }}
@keyframes orr-tw {{ 50% {{ opacity: .15; }} }}
@media (prefers-reduced-motion: reduce) {{ .orr-orb, .orr-tw {{ animation: none; }} }}
"""
    return "\n".join(line for line in rules.splitlines() if line.strip())


# ---------------------------------------------------------------- the planets
VIEWS = ("Today", "Since purchase")


def _num(v):
    try:
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def bodies(weights: dict[str, float], quotes: dict, tickers: list[str],
           gains: dict[str, float | None] | None = None) -> tuple[list[dict], bool]:
    """Planets to draw, and whether they are your real holdings.

    With weights (account unlocked): one planet per holding; share = % of invested value; impact is
    re-based to the priced holdings, the same way holdings_lib.contributions() does it; gain = % since purchase.
    Without weights (locked or not connected): the watchlist, all the same size, no impact, no gain.
    """
    def move(sym):
        q = quotes.get(sym) or {}
        return _num(q.get("dp")) if q.get("c") else None

    gains = gains or {}
    if weights:
        out = [{"symbol": s, "share": float(w), "move": move(s), "gain": _num(gains.get(s))} for s, w in weights.items() if _num(w)]
        priced = sum(b["share"] for b in out if b["move"] is not None)
        for b in out:
            b["impact"] = (b["share"] / priced * b["move"]) if (priced and b["move"] is not None) else None
        return sorted(out, key=lambda b: b["share"], reverse=True), True
    syms = list(dict.fromkeys(tickers))
    return [{"symbol": s, "share": 100 / len(syms), "move": move(s), "impact": None, "gain": None} for s in syms], False


def _sg(v, d=2):
    return "—" if v is None else ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.{d}f}"


def orbit_seconds(mv: float | None) -> float | None:
    """Bigger move, faster orbit. None (no quote) means the planet holds still."""
    if mv is None:
        return None
    return round(min(300.0, max(14.0, 90.0 / (0.25 + abs(mv)))), 1)


def since_radius(gain: float | None, best: float, r_in: float = 80, r_out: float = 186) -> float:
    """Since-purchase view: 0% or a loss sits on the innermost orbit, the best gain on the outermost."""
    if gain is None or best <= 0 or gain <= 0:
        return r_in
    return r_in + (r_out - r_in) * min(1.0, gain / best)


def summary(planets: list[dict], real: bool, view: str = "Today") -> dict:
    """The sun's number and the help/drag lines, for either view."""
    since = view == "Since purchase" and real
    if since:
        known = [b for b in planets if b.get("gain") is not None]
        tot = sum(b["share"] for b in known)
        value = sum(b["share"] * b["gain"] for b in known) / tot if tot else None
        ranked = [(b["symbol"], b["gain"]) for b in known]
        return {"label": "SINCE PURCHASE (WEIGHTED)", "value": value, "unit": "%", "help": "Grown most", "drag": "Grown least",
                "best": max(ranked, key=lambda r: r[1]) if ranked else None, "worst": min(ranked, key=lambda r: r[1]) if ranked else None}
    priced = [b for b in planets if b["move"] is not None]
    key = "impact" if real else "move"
    if real:
        value = sum(b["impact"] for b in priced if b["impact"] is not None) if priced else None
    else:
        value = sum(b["move"] for b in priced) / len(priced) if priced else None
    ranked = [(b["symbol"], b[key]) for b in priced if b.get(key) is not None]
    return {"label": "YOUR PORTFOLIO TODAY (EST.)" if real else "WATCHLIST AVERAGE TODAY", "value": value,
            "unit": " pp" if real else "%", "help": "Biggest help", "drag": "Biggest drag",
            "best": max(ranked, key=lambda r: r[1]) if ranked else None, "worst": min(ranked, key=lambda r: r[1]) if ranked else None}


# ---------------------------------------------------------------- the scene
def _t(x, y, s, fill, size, fam="Cormorant Garamond, Georgia, serif", anchor="start", extra=""):
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{fill}" font-size="{size}" font-family="{fam}"{extra}>{s}</text>'


def scene(planets: list[dict], real: bool, view: str = "Today", picked: str | None = None, interactive: bool = False) -> str:
    """One-line HTML for the orrery. Safe for st.markdown: no <style>, no blank lines, no dollar signs.

    interactive=True marks each planet and legend row as a button (data-sym) for the component to wire up.
    """
    since = view == "Since purchase" and real
    shown = planets[:MAX_BODIES]
    more = len(planets) - len(shown)
    sm = summary(planets, real, view)

    def hit(sym, what):
        if not interactive:
            return ""
        return f' class="orr-hit" data-sym="{escape(sym)}" tabindex="0" role="button" aria-label="{escape(what)}"'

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
    best_gain = max((b["gain"] for b in shown if b.get("gain") is not None), default=0)
    for i, b in enumerate(shown):
        if since:
            r = since_radius(b.get("gain"), best_gain)
            sign = b.get("gain") or 0
            secs = 120.0 if b.get("gain") is not None else None       # calm, even pace; distance tells the story
        else:
            r = 186 - i * ((186 - 80) / max(n - 1, 1)) if n > 1 else 140
            sign = b["move"] or 0
            secs = orbit_seconds(b["move"])
        pr = 8 + 14 * math.sqrt(b["share"] / big)
        colr = UP if sign > 0 else DOWN if sign < 0 else FLAT
        start = (i * 137.5) % 360
        back = sign < 0
        cls = f' class="orr-orb{" orr-rev" if back else ""}" style="transform-origin:{cx}px {cy}px;animation-duration:{secs}s"' if secs else ""
        px = round(cx + r)
        # The label turns back by the same amounts the planet turns, so it always reads upright.
        counter = (f' class="orr-orb{"" if back else " orr-rev"}" style="transform-origin:{px}px {cy}px;animation-duration:{secs}s"'
                   if secs else "")
        label = _t(px, f"{cy + pr + 16:.0f}", escape(b["symbol"]), INK, 13, "Cinzel, Georgia, serif", "middle")
        ring = (f'<circle cx="{px}" cy="{cy}" r="{pr + 7:.1f}" fill="none" stroke="{INK}" stroke-width="2" stroke-dasharray="4 4"></circle>'
                if picked == b["symbol"] else "")
        what = f'{b["symbol"]}: open details'
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{r:.0f}" fill="none" stroke="{RING}" stroke-width="1" stroke-dasharray="3 6" opacity="0.55"></circle>')
        o.append(f'<g{cls}><g transform="rotate({start:.1f} {cx} {cy})"><line x1="{cx}" y1="{cy}" x2="{px}" y2="{cy}" stroke="{RING}" stroke-width="0.8" opacity="0.4"></line>'
                 f'<g{hit(b["symbol"], what)}><circle cx="{px}" cy="{cy}" r="{max(pr, 14):.1f}" fill="{SKY}" opacity="0"></circle>'
                 f'<circle cx="{px}" cy="{cy}" r="{pr:.1f}" fill="{colr}" stroke="{RING}" stroke-width="2"></circle>{ring}</g>'
                 f'<g transform="rotate({-start:.1f} {px} {cy})"><g{counter}>{label}</g></g></g></g>')

    o.append(f'<circle cx="{cx}" cy="{cy}" r="58" fill="{RING}" opacity="0.12"></circle><circle cx="{cx}" cy="{cy}" r="42" fill="{UP}"></circle>')
    sun = _sg(sm["value"], 1 if since else 2) + ("%" if sm["value"] is not None else "")
    o.append(_t(cx, cy + 7, sun, SKY, 19, "Cinzel, Georgia, serif", "middle", ' font-weight="600"'))

    # legend (left); in interactive mode each row is a big, still click target
    o.append(_t(36, 44, "YOUR HOLDINGS" if real else "YOUR WATCHLIST", RING, 12, "Cinzel, Georgia, serif", extra=' letter-spacing="3"'))
    for i, b in enumerate(shown):
        y = 76 + i * 44
        if since:
            line = f"{b['share']:.1f}% · {_sg(b.get('gain'), 1)}% since purchase"
        else:
            share = f"{b['share']:.1f}% · " if real else ""
            imp = f" · {_sg(b['impact'])} pp" if real and b["impact"] is not None else ""
            line = f"{share}{_sg(b['move'])}%{imp}{' · orbiting backward' if (b['move'] or 0) < 0 else ''}"
        mark = (f'<rect x="24" y="{y - 22}" width="300" height="44" rx="6" fill="{RING}" opacity="{0.14 if picked == b["symbol"] else 0}"></rect>'
                if interactive else "")
        o.append(f'<g{hit(b["symbol"], b["symbol"] + ": open details")}>{mark}'
                 + _t(36, y, escape(b["symbol"]), INK, 19, extra=' font-weight="600"') + _t(36, y + 18, line, DIM, 13) + "</g>")
    if more > 0:
        o.append(_t(36, 76 + n * 44, f"+{more} more not drawn", DIM, 13, extra=' font-style="italic"'))

    # summary (right)
    o.append(_t(1084, 60, sm["label"], RING, 12, "Cinzel, Georgia, serif", "end", ' letter-spacing="2"'))
    o.append(_t(1084, 112, sun, INK, 52, anchor="end", extra=' font-weight="600"'))
    if sm["best"] and sm["worst"]:
        unit = "%" if since else sm["unit"]
        d = 1 if since else 2
        o.append(_t(1084, 160, f"{sm['help']} · {escape(sm['best'][0])} {_sg(sm['best'][1], d)}{unit}", INK, 16, anchor="end"))
        o.append(_t(1084, 184, f"{sm['drag']} · {escape(sm['worst'][0])} {_sg(sm['worst'][1], d)}{unit}", DIM, 16, anchor="end"))
    if since:
        notes = ("Planet size = share of your portfolio", "Farther out = grown more since you bought it")
    else:
        notes = ("Planet size = share of your portfolio" if real else "Locked: equal sizes, so nothing about your holdings shows",
                 "Speed = today's move · down today = orbiting backward")
    if interactive:
        o.append(_t(1084, 362, "Click a planet or a name for details", RING, 13, anchor="end"))
    o.append(_t(1084, 384, notes[0], DIM, 13, anchor="end", extra=' font-style="italic"'))
    o.append(_t(1084, 402, notes[1], DIM, 13, anchor="end", extra=' font-style="italic"'))

    if since:
        parts = [f"{escape(b['symbol'])} {_sg(b.get('gain'), 1)} percent since purchase, {b['share']:.1f} percent of portfolio" for b in shown]
    else:
        parts = [f"{escape(b['symbol'])} {_sg(b['move'])} percent today" + (f", {b['share']:.1f} percent of portfolio" if real else "") for b in shown]
    aria = f"Orrery of your {'holdings' if real else 'watchlist'}. {sm['label'].capitalize()}: {sun.replace('%', ' percent')}. " + "; ".join(parts) + "."
    svg = (f'<svg viewBox="0 0 1120 420" width="100%" role="img" aria-label="{escape(aria)}" style="display:block">'
           + "".join(o) + "</svg>")
    return f'<div class="orr-scene">{svg}</div>'


# ---------------------------------------------------------------- picking a planet
def next_pick(current: str | None, value, seen) -> tuple[str | None, object]:
    """What a component value means: a new click picks that planet, clicking the picked one again closes it.
    Returns (pick, seen). Anything that isn't a fresh {"sym", "n"} leaves things as they are."""
    if not isinstance(value, dict) or "sym" not in value or value.get("n") == seen:
        return current, seen
    sym = str(value["sym"])
    return (None if sym == current else sym), value.get("n")


def details(sym: str, planets: list[dict], quotes: dict, names: dict[str, str], real: bool) -> dict | None:
    """Everything the detail card shows for one planet. Percent only, plus the share price."""
    b = next((p for p in planets if p["symbol"] == sym), None)
    if b is None:
        return None
    q = quotes.get(sym) or {}
    price = _num(q.get("c"))
    return {
        "symbol": sym, "name": names.get(sym) or "", "price": price if price else None, "move": b["move"],
        "share": b["share"] if real else None, "impact": b["impact"] if real else None,
        "gain": b.get("gain") if real else None, "real": real,
    }


# ---------------------------------------------------------------- the component
COMPONENT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
__FONTS__
html,body{margin:0;background:transparent}
__CSS__
.orr-scene{margin:0}
.orr-hit{cursor:pointer;outline:none}
.orr-hit:focus-visible circle:nth-child(2),.orr-hit:focus-visible rect{stroke:#f2e8d5;stroke-width:3;opacity:1}
</style></head><body>
<div id="root"></div>
<script>
var n = 0, last = null;
function post(type, data) { var m = { isStreamlitMessage: true, type: type }; for (var k in data) m[k] = data[k]; window.parent.postMessage(m, '*'); }
function fit() { post('streamlit:setFrameHeight', { height: Math.ceil(document.documentElement.getBoundingClientRect().height) }); }
function pick(sym) { n += 1; post('streamlit:setComponentValue', { value: { sym: sym, n: Date.now() + '-' + n }, dataType: 'json' }); }
function wire() {
  document.querySelectorAll('[data-sym]').forEach(function (el) {
    el.addEventListener('click', function () { pick(el.getAttribute('data-sym')); });
    el.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(el.getAttribute('data-sym')); } });
  });
}
window.addEventListener('message', function (e) {
  var d = e.data; if (!d || d.type !== 'streamlit:render') return;
  var html = (d.args || {}).html || '';
  if (html !== last) { last = html; document.getElementById('root').innerHTML = html; wire(); }
  fit();
});
window.addEventListener('resize', fit);
post('streamlit:componentReady', { apiVersion: 1 });
fit();
</script></body></html>"""


def component_html() -> str:
    """The component page. Its CSS is the scene's own rules (an iframe doesn't see the page's stylesheet)."""
    scene_rules = "\n".join(line for line in theme_css("dark").splitlines() if ".orr-" in line or "@keyframes orr" in line or "orr-tw" in line)
    return COMPONENT.replace("__FONTS__", FONTS).replace("__CSS__", scene_rules)


def component_dir() -> str:
    """A folder holding index.html, named by a hash of its content so a redeploy can never serve a stale copy."""
    import hashlib
    import tempfile
    from pathlib import Path
    html = component_html()
    d = Path(tempfile.gettempdir()) / ("ix_orrery_" + hashlib.sha256(html.encode("utf-8")).hexdigest()[:12])
    f = d / "index.html"
    if not f.exists() or f.read_text(encoding="utf-8") != html:
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(html, encoding="utf-8")
    return str(d)


_COMPONENT: tuple | None = None


def _component(st):
    """The declared component, made once per process (same pattern as the Ask box)."""
    global _COMPONENT
    try:
        declare = st.components.v1.declare_component
    except AttributeError:
        import streamlit.components.v1 as components
        declare = components.declare_component
    if _COMPONENT is None or _COMPONENT[0] is not declare:
        _COMPONENT = (declare, declare("ix_orrery", path=component_dir()))
    return _COMPONENT[1]


def _card(st, info: dict) -> None:
    """The detail card under the orrery, in plain Streamlit so it matches every other card."""
    import ui
    with st.container(border=True):
        head = f"**{info['symbol']}**" + (f" · {info['name']}" if info["name"] else "")
        ui.label("In focus")
        st.markdown(ui.esc(head))
        cols = st.columns(5 if info["real"] else 2)
        cols[0].metric("Price", f"${info['price']:,.2f}" if info["price"] else "—")
        cols[1].metric("Today", (_sg(info["move"]) + "%") if info["move"] is not None else "—")
        if info["real"]:
            cols[2].metric("Share of portfolio", f"{info['share']:.1f}%")
            cols[3].metric("Impact today", (_sg(info["impact"]) + " pp") if info["impact"] is not None else "—",
                           help="Percentage points this holding added to or took from your portfolio today.")
            cols[4].metric("Since purchase", (_sg(info["gain"], 1) + "%") if info["gain"] is not None else "—")
        a, b = st.columns([3, 1])
        with a:
            ui.deep_dive_button(info["symbol"], f"orrery_deep_{info['symbol']}", f"Open {info['symbol']} in Stock Deep-Dive →")
        if b.button("Close", key="orrery_close"):
            st.session_state.pop("orrery_pick", None)
            st.rerun()


def show(weights: dict[str, float], quotes: dict, tickers: list[str],
         gains: dict[str, float | None] | None = None, names: dict[str, str] | None = None) -> None:
    """Draw the orrery with its view switch and, if a planet is picked, its detail card (only call when is_on())."""
    import streamlit as st
    ss = st.session_state
    planets, real = bodies(weights, quotes, tickers, gains)
    if not planets:
        return
    view = "Today"
    if real:
        choice = st.segmented_control("Orrery view", VIEWS, default="Today", key="orrery_view", label_visibility="collapsed")
        view = choice if choice in VIEWS else "Today"
    syms = {p["symbol"] for p in planets}
    pick, seen = next_pick(ss.get("orrery_pick"), ss.get("orrery_comp"), ss.get("orrery_seen"))
    pick = pick if pick in syms else None
    ss["orrery_pick"], ss["orrery_seen"] = pick, seen
    redraw = False
    try:
        comp = _component(st)
        value = comp(html=scene(planets, real, view, pick, interactive=True), key="orrery_comp", default=None)
        after = next_pick(pick, value, seen)          # a click that arrived with this run: redraw with it
        if after != (pick, seen):
            ss["orrery_pick"], ss["orrery_seen"] = after[0] if after[0] in syms else None, after[1]
            redraw = True
    except Exception:  # noqa: BLE001  (component can't load: still show the scene, pick by name instead)
        st.markdown(scene(planets, real, view, pick), unsafe_allow_html=True)
        chosen = st.pills("Details for", [p["symbol"] for p in planets], key="orrery_pills")
        pick = chosen if chosen in syms else None
    if redraw:
        st.rerun()
    if pick:
        info = details(pick, planets, quotes, names or {}, real)
        if info:
            _card(st, info)
