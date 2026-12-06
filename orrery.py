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
  * show() puts it on the page as a small component (plain HTML, no build step, like the Ask box).
    Clicking a planet, or its name, zooms into it: the planet moves to the left and its numbers fade in
    on the right, with Open in Stock Deep-Dive and Back. The zoom runs in the browser; only the Deep-Dive
    button talks to Python. Orbits pause while the pointer is over the scene, so planets are easy to click.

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


# ---------------------------------------------------------------- the focus view
def details(sym: str, planets: list[dict], quotes: dict, names: dict[str, str], real: bool) -> dict | None:
    """Raw numbers for one planet. Percent only, plus the share price."""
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


def _tone(v):
    return "up" if (v or 0) > 0 else "down" if (v or 0) < 0 else ""


def focus_info(planets: list[dict], quotes: dict, names: dict[str, str], real: bool) -> dict[str, dict]:
    """What the focus view shows for each planet, already formatted (the browser only places it).

    Unlocked: six even cells. Locked: two, and nothing about your holdings.
    """
    out = {}
    by_weight = {b["symbol"]: i + 1 for i, b in enumerate(planets)}
    for b in planets:
        d = details(b["symbol"], planets, quotes, names, real)
        cells = [["Price", f"${d['price']:,.2f}" if d["price"] else "—", ""],
                 ["Today", (_sg(d["move"]) + "%") if d["move"] is not None else "—", _tone(d["move"])]]
        if real:
            cells += [["Impact today", (_sg(d["impact"]) + " pp") if d["impact"] is not None else "—", _tone(d["impact"])],
                      ["Share of portfolio", f"{d['share']:.1f}%", ""],
                      ["Since purchase", (_sg(d["gain"], 1) + "%") if d["gain"] is not None else "—", _tone(d["gain"])],
                      ["Size rank", f"#{by_weight[b['symbol']]} of {len(planets)}", ""]]
        sign = b.get("move") or 0
        out[b["symbol"]] = {"symbol": d["symbol"], "name": d["name"], "cells": cells,
                            "color": UP if sign > 0 else DOWN if sign < 0 else FLAT}
    return out


def deep_request(value, seen) -> tuple[str | None, object]:
    """A fresh {"deep": SYMBOL, "n": id} from the component means: open that symbol in Stock Deep-Dive.
    Returns (symbol or None, seen)."""
    if not isinstance(value, dict) or not value.get("deep") or value.get("n") == seen:
        return None, seen
    return str(value["deep"]), value.get("n")


# ---------------------------------------------------------------- the component
COMPONENT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
__FONTS__
html,body{margin:0;background:transparent}
__CSS__
#wrap{position:relative;border-radius:14px;overflow:hidden}
#stage .orr-scene{margin:0}
#stage svg{transform-origin:50% 50%;transition:transform .85s cubic-bezier(.65,0,.25,1),opacity .6s ease .15s}
.orr-hit{cursor:pointer;outline:none}
.orr-hit:focus-visible circle:nth-child(2),.orr-hit:focus-visible rect{stroke:#f2e8d5;stroke-width:3;opacity:1}
.focused .orr-orb{animation-play-state:paused}
#focus{position:absolute;inset:0;display:grid;grid-template-columns:44% 56%;align-items:center;opacity:0;pointer-events:none;
  background:radial-gradient(circle at 22% 50%,rgba(212,168,90,.16),transparent 52%),#0c0a07;transition:opacity .55s ease;
  font-family:Jost,Inter,system-ui,sans-serif;color:#f2e8d5}
#focus.open{opacity:1;pointer-events:auto}
#fplanet{display:flex;align-items:center;justify-content:center;height:100%}
#fplanet svg{width:min(290px,78%);height:auto;overflow:visible;transition:transform .95s cubic-bezier(.2,.75,.2,1)}
.fring{transform-origin:150px 150px;animation:fring 26s linear infinite}
@keyframes fring{to{transform:rotate(360deg)}}
#finfo{padding:24px 56px 24px 12px}
.m{opacity:0;transform:translateY(12px);transition:opacity .55s ease,transform .55s ease}
#focus.open .m{opacity:1;transform:none}
.kick{font-family:Cinzel,Georgia,serif;font-size:12px;letter-spacing:.3em;color:#d4a85a}
.ttl{font-family:'Cormorant Garamond',Georgia,serif;font-weight:600;font-size:56px;line-height:1.02;margin-top:6px}
.nm{font-family:'Cormorant Garamond',Georgia,serif;font-style:italic;font-size:21px;color:#b9ab92;min-height:1em}
.grid{display:grid;gap:14px 28px;margin:22px 0 24px;padding-top:18px;border-top:1px solid rgba(212,168,90,.30)}
.lab{font-size:11px;font-weight:600;letter-spacing:.16em;text-transform:uppercase;color:#b9ab92}
.val{font-family:'Cormorant Garamond',Georgia,serif;font-weight:600;font-size:34px;line-height:1.15;font-variant-numeric:tabular-nums}
.val.up{color:#e9c46a}.val.down{color:#9fc0e6}
.acts{display:flex;flex-wrap:wrap;gap:12px}
.acts button{font:600 14px Jost,Inter,system-ui,sans-serif;min-height:44px;padding:0 20px;border-radius:10px;cursor:pointer;transition:box-shadow .2s,border-color .2s}
.acts .go{background:#d4a85a;color:#0c0a07;border:1px solid #d4a85a}
.acts .back{background:transparent;color:#f2e8d5;border:1px solid rgba(212,168,90,.45)}
.acts button:hover{box-shadow:0 0 0 1px #d4a85a,0 6px 22px -10px rgba(212,168,90,.5)}
.acts button:focus-visible{outline:2px solid #f2e8d5;outline-offset:2px}
@media (max-width:720px){#focus{position:relative;inset:auto;display:none;grid-template-columns:1fr}#focus.open{display:grid}
  #fplanet svg{width:150px}#finfo{padding:8px 20px 22px}.ttl{font-size:42px}.val{font-size:28px}
  #wrap.focused #stage{display:none}}
@media (prefers-reduced-motion:reduce){#stage svg,#fplanet svg,.m,#focus{transition:none}.fring{animation:none}}
</style></head><body>
<div id="wrap"><div id="stage"></div>
<div id="focus" role="dialog" aria-modal="false" aria-labelledby="fttl">
  <div id="fplanet"></div>
  <div id="finfo">
    <div class="kick m">IN FOCUS</div>
    <div class="ttl m" id="fttl"></div>
    <div class="nm m" id="fname"></div>
    <div class="grid" id="fgrid"></div>
    <div class="acts m"><button class="go" id="fgo" type="button"></button><button class="back" id="fback" type="button">&larr; Back to the orrery</button></div>
  </div>
</div></div>
<script>
var last = null, info = {}, current = null, n = 0;
var wrap = document.getElementById('wrap'), stage = document.getElementById('stage'), focusEl = document.getElementById('focus');
function post(type, data) { var m = { isStreamlitMessage: true, type: type }; for (var k in data) m[k] = data[k]; window.parent.postMessage(m, '*'); }
function fit() { post('streamlit:setFrameHeight', { height: Math.ceil(wrap.getBoundingClientRect().height) }); }
function svg() { return stage.querySelector('svg'); }
function bigPlanet(color) {
  return '<svg viewBox="0 0 300 300" aria-hidden="true"><defs><radialGradient id="g" cx="35%" cy="32%" r="75%">' +
    '<stop offset="0" stop-color="#fffaf0"/><stop offset=".28" stop-color="' + color + '"/><stop offset="1" stop-color="#1a1209"/></radialGradient></defs>' +
    '<circle cx="150" cy="150" r="142" fill="' + color + '" opacity=".10"/><circle cx="150" cy="150" r="112" fill="' + color + '" opacity=".10"/>' +
    '<g class="fring"><ellipse cx="150" cy="150" rx="140" ry="34" fill="none" stroke="#d4a85a" stroke-width="2" opacity=".55" transform="rotate(-18 150 150)"/>' +
    '<circle cx="290" cy="150" r="6" fill="#f2e8d5" transform="rotate(-18 150 150)"/></g>' +
    '<circle cx="150" cy="150" r="84" fill="url(#g)" stroke="#d4a85a" stroke-width="2.5"/></svg>';
}
function fill(sym) {
  var d = info[sym]; if (!d) return false;
  document.getElementById('fplanet').innerHTML = bigPlanet(d.color);
  document.getElementById('fttl').textContent = d.symbol;
  document.getElementById('fname').textContent = d.name || '';
  var g = document.getElementById('fgrid'); g.innerHTML = '';
  g.style.gridTemplateColumns = 'repeat(' + (d.cells.length > 2 ? 3 : 2) + ', minmax(0, 1fr))';
  d.cells.forEach(function (c) {
    var cell = document.createElement('div'); cell.className = 'm';
    var l = document.createElement('div'); l.className = 'lab'; l.textContent = c[0];
    var v = document.createElement('div'); v.className = 'val ' + (c[2] || ''); v.textContent = c[1];
    cell.appendChild(l); cell.appendChild(v); g.appendChild(cell);
  });
  document.getElementById('fgo').textContent = 'Open ' + d.symbol + ' in Stock Deep-Dive →';
  var ms = focusEl.querySelectorAll('.m');
  for (var i = 0; i < ms.length; i++) ms[i].style.transitionDelay = (0.45 + i * 0.07) + 's';
  return true;
}
function planetBox(sym) {
  var el = stage.querySelector('[data-sym="' + CSS.escape(sym) + '"]');
  var c = el && el.querySelector('circle:nth-child(2)'); if (!c) return null;
  var r = c.getBoundingClientRect(), s = svg().getBoundingClientRect();
  return { x: r.left + r.width / 2 - s.left, y: r.top + r.height / 2 - s.top, size: r.width, sw: s.width, sh: s.height };
}
function open(sym, instant) {
  if (!fill(sym)) return;
  var b = planetBox(sym), sv = svg();
  current = sym; wrap.classList.add('focused');
  if (instant) { focusEl.style.transition = 'none'; Array.prototype.forEach.call(focusEl.querySelectorAll('.m'), function (m) { m.style.transition = 'none'; }); }
  if (b && sv && !instant) {
    sv.style.transformOrigin = b.x + 'px ' + b.y + 'px';
    sv.style.transform = 'scale(4)'; sv.style.opacity = '0';
    var ps = document.querySelector('#fplanet svg'), pr = ps.getBoundingClientRect(), wr = wrap.getBoundingClientRect();
    if (pr.width) {
    var dx = (b.x - (pr.left - wr.left + pr.width / 2)), dy = (b.y - (pr.top - wr.top + pr.height / 2));
    var sc = Math.max(0.08, b.size / (pr.width * 0.56));
    ps.style.transition = 'none'; ps.style.transform = 'translate(' + dx + 'px,' + dy + 'px) scale(' + sc + ')';
    ps.getBoundingClientRect();
    ps.style.transition = ''; requestAnimationFrame(function () { ps.style.transform = 'none'; });
    }
  } else if (sv) { sv.style.transition = 'none'; sv.style.transform = 'scale(4)'; sv.style.opacity = '0'; }
  focusEl.classList.add('open');
  if (instant) { focusEl.getBoundingClientRect(); focusEl.style.transition = ''; Array.prototype.forEach.call(focusEl.querySelectorAll('.m'), function (m) { m.style.transition = ''; }); }
  setTimeout(function () { document.getElementById('fback').focus({ preventScroll: true }); }, instant ? 0 : 700);
  fit();
}
function close() {
  var sym = current; current = null;
  Array.prototype.forEach.call(focusEl.querySelectorAll('.m'), function (m) { m.style.transitionDelay = '0s'; });
  focusEl.classList.remove('open');
  var sv = svg(); if (sv) { sv.style.transition = ''; sv.style.transform = 'none'; sv.style.opacity = '1'; }
  setTimeout(function () { wrap.classList.remove('focused'); fit();
    var el = sym && stage.querySelector('[data-sym="' + CSS.escape(sym) + '"]'); if (el) el.focus({ preventScroll: true }); }, 650);
}
function wire() {
  stage.querySelectorAll('[data-sym]').forEach(function (el) {
    el.addEventListener('click', function () { open(el.getAttribute('data-sym')); });
    el.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(el.getAttribute('data-sym')); } });
  });
}
document.getElementById('fback').onclick = close;
document.getElementById('fgo').onclick = function () { if (current) { n += 1; post('streamlit:setComponentValue', { value: { deep: current, n: Date.now() + '-' + n }, dataType: 'json' }); } };
document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && current) close(); });
window.addEventListener('message', function (e) {
  var d = e.data; if (!d || d.type !== 'streamlit:render') return;
  var a = d.args || {}; info = a.info || {};
  if (a.html !== last) {
    last = a.html; stage.innerHTML = a.html || ''; wire();
    if (current) { if (info[current]) open(current, true); else { current = null; focusEl.classList.remove('open'); wrap.classList.remove('focused'); } }
  }
  fit();
});
window.addEventListener('resize', fit);
post('streamlit:componentReady', { apiVersion: 1 });
fit();
</script></body></html>"""

FOCUS_FONTS = ("@import url('https://fonts.googleapis.com/css2?family=Cinzel:wght@400;600"
               "&family=Cormorant+Garamond:ital,wght@0,500;0,600;1,500&family=Jost:wght@400;500;600&display=swap');")


def component_html() -> str:
    """The component page. Its CSS is the scene's own rules (an iframe doesn't see the page's stylesheet)."""
    scene_rules = "\n".join(line for line in theme_css("dark").splitlines() if ".orr-" in line or "@keyframes orr" in line or "orr-tw" in line)
    return COMPONENT.replace("__FONTS__", FOCUS_FONTS).replace("__CSS__", scene_rules)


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
    """Fallback only (if the component can't load): the same numbers as a plain Streamlit card."""
    import ui
    with st.container(border=True):
        ui.label("In focus")
        st.markdown(ui.esc(f"**{info['symbol']}**" + (f" · {info['name']}" if info["name"] else "")))
        cells = info["cells"]
        cols = st.columns(3 if len(cells) > 2 else 2)
        for i, (lab, val, _) in enumerate(cells):
            cols[i % len(cols)].metric(lab, val)
        ui.deep_dive_button(info["symbol"], f"orrery_deep_{info['symbol']}", f"Open {info['symbol']} in Stock Deep-Dive →")


def show(weights: dict[str, float], quotes: dict, tickers: list[str],
         gains: dict[str, float | None] | None = None, names: dict[str, str] | None = None) -> None:
    """Draw the orrery with its view switch (only call when is_on()). Picking a planet happens in the browser."""
    import streamlit as st
    ss = st.session_state
    planets, real = bodies(weights, quotes, tickers, gains)
    if not planets:
        return
    view = "Today"
    if real:
        choice = st.segmented_control("Orrery view", VIEWS, default="Today", key="orrery_view", label_visibility="collapsed")
        view = choice if choice in VIEWS else "Today"
    info = focus_info(planets, quotes, names or {}, real)
    deep = None
    try:
        comp = _component(st)
        value = comp(html=scene(planets, real, view, interactive=True), info=info, key="orrery_comp", default=None)
        deep, ss["orrery_seen"] = deep_request(value, ss.get("orrery_seen"))
    except Exception:  # noqa: BLE001  (component can't load: still show the scene, pick by name instead)
        st.markdown(scene(planets, real, view), unsafe_allow_html=True)
        chosen = st.pills("Details for", [p["symbol"] for p in planets], key="orrery_pills")
        if chosen in info:
            _card(st, info[chosen])
    if deep:
        ss["deep_symbol"] = deep
        st.switch_page("pages/8_Deep_Dive.py")
