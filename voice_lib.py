"""
Talk to your Daily Brief. A small mic panel: tap it, ask "what is today's briefing", and it reads the brief out loud.

How it works (all free, no AI, nothing leaves your browser except what your browser's own speech service does):
  * The brief is already written by rules (brief_text.py). This module turns it into speakable sentences.
  * Listening uses the browser's speech recognition (Chrome, Edge, Safari). Speaking uses the browser's built-in voice.
  * What you say is matched against a short keyword table (INTENTS) to pick the whole brief or one section.
  * The panel is one self-contained HTML block; the brief text is embedded in it, so no round trip to the server.

Browsers only allow a microphone after a tap, so it can't listen the moment the page opens. Everything is percent-only,
same as the page. Streamlit is not imported here, so this stays easy to test.
"""

from __future__ import annotations

import json
import re

Section = tuple[str, list[str]]

# Section title -> key the keyword table points at. Titles come from brief_text.write_brief.
SECTION_KEYS = {
    "Bottom line": "bottom",
    "What drove it": "drove",
    "Price vs. analysts": "analysts",
    "Coming up": "coming",
    "Paper trail": "filings",
    "Worth a closer look": "worth",
}

# First match wins, so the specific sections come before the catch-all "all". A trailing * allows a short ending
# of up to three letters (brief* hears brief, briefs, briefing, but not briefcase). Words are matched whole, so "sec" never fires inside "second".
INTENTS = [
    {"key": "stop", "words": ["stop", "quiet", "cancel", "enough", "shut up", "be quiet"]},
    {"key": "drove", "words": ["drove", "move*", "mover*", "why", "what changed"]},
    {"key": "analysts", "words": ["analyst*", "price target*", "ratings"]},
    {"key": "coming", "words": ["coming up", "earnings", "calendar", "upcoming", "next week"]},
    {"key": "filings", "words": ["filing*", "paper trail", "sec filings"]},
    {"key": "worth", "words": ["worth*", "closer look", "look at", "watch"]},
    {"key": "bottom", "words": ["bottom line", "headline*", "how am i doing", "how did i do", "how is my portfolio", "how are my stocks"]},
    {"key": "all", "words": ["brief*", "summary", "summarize", "update", "catch me up", "what happened", "going on", "news"]},
]

# The matcher that runs in the browser. Kept as plain text here so a test can run this exact code under node.
ROUTER_JS = r"""
function norm(s) { return String(s).toLowerCase().replace(/[’']/g, '').replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim(); }
function has(t, w) {
  var star = /\*$/.test(w), base = w.replace(/\*$/, '');
  return new RegExp('(^| )' + base + (star ? '[a-z]{0,3}' : '') + '( |$)').test(t);
}
function route(heard) {
  var t = norm(heard);
  for (var i = 0; i < INTENTS.length; i++) {
    for (var j = 0; j < INTENTS[i].words.length; j++) { if (has(t, INTENTS[i].words[j])) return INTENTS[i].key; }
  }
  return null;
}
"""


# ---------------------------------------------------------------- turning the brief into speech
def speakable(text: str) -> str:
    """Make one brief sentence easy to hear: no markdown, symbols spelled out."""
    t = str(text or "")
    t = t.replace("**", "").replace("`", "")
    t = re.sub(r"\bpp\b", "percentage points", t)
    t = t.replace("vs.", "versus")
    t = re.sub(r"(?<![\w.])\+(?=\d)", "plus ", t)
    t = re.sub(r"(?<![\w.])[-−](?=\d)", "minus ", t)
    t = t.replace("%", " percent")
    t = re.sub(r"[▲↑]", "up ", t)
    t = re.sub(r"[▼↓]", "down ", t)
    t = re.sub(r"[→·•|]", ", ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([,.;:!?])", r"\1", t)


def _sentence(text: str) -> str:
    s = speakable(text)
    return s if not s or s[-1] in ".!?" else s + "."


def answers(sections: list[Section], greeting: str = "") -> dict[str, str]:
    """{'all': whole brief, 'bottom': ..., 'drove': ...} as speakable text. Empty sections are left out."""
    out: dict[str, str] = {}
    whole: list[str] = [greeting.strip()] if greeting.strip() else []
    for title, bullets in sections or []:
        lines = [_sentence(b) for b in bullets if speakable(b)]
        if not lines:
            continue
        block = " ".join([_sentence(title)] + lines)
        whole.append(block)
        key = SECTION_KEYS.get(title)
        if key:
            out[key] = " ".join(lines)
    if len(whole) > (1 if greeting.strip() else 0):
        out["all"] = " ".join(whole)
    return out


# ---------------------------------------------------------------- the panel
def js_json(obj) -> str:
    """JSON that is safe inside a <script> block: nothing in it can close the tag or start markup.
    Headlines in the brief come from the internet, so this is not optional."""
    s = json.dumps(obj, ensure_ascii=True)
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


PANEL = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
html,body{margin:0;background:transparent;font-family:Inter,system-ui,-apple-system,'Segoe UI',sans-serif;color:__TEXT__}
.wrap{border:1px solid __BORDER__;border-radius:12px;padding:14px 16px;background:__CARD__;display:flex;flex-direction:column;gap:10px}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
button{font:inherit;font-weight:600;min-height:44px;padding:0 16px;border-radius:10px;border:1px solid __BORDER__;background:transparent;color:__TEXT__;cursor:pointer}
button.primary{background:__ACCENT__;color:__ONACCENT__;border-color:__ACCENT__}
button:hover{border-color:__ACCENT__}
button.ready{animation:ring 1.8s ease-out infinite}
@keyframes ring{0%{box-shadow:0 0 0 0 __ACCENT__}70%{box-shadow:0 0 0 10px transparent}100%{box-shadow:0 0 0 0 transparent}}
button:focus-visible{outline:2px solid __ACCENT__;outline-offset:2px}
button[disabled]{opacity:.5;cursor:default}
.dot{width:10px;height:10px;border-radius:50%;background:__MUTED__;display:inline-block;margin-right:8px}
.live .dot{background:#d03b3b;animation:p 1.1s ease-in-out infinite}
.talk .dot{background:__ACCENT__}
@keyframes p{50%{opacity:.35}}
#status{font-size:14px;line-height:1.5;color:__MUTED__;min-height:21px}
#heard{font-size:13px;color:__MUTED__}
@media (prefers-reduced-motion:reduce){.live .dot,button.ready{animation:none}}
</style></head><body>
<div class="wrap" id="box">
  <div class="row">
    <button class="primary__READYCLS__" id="mic" type="button" aria-label="Ask out loud">Tap and ask</button>
    <button id="read" type="button">Read my brief</button>
    <button id="stop" type="button" disabled>Stop</button>
  </div>
  <div id="status" role="status" aria-live="polite"><span class="dot"></span><span id="msg">__HELLO__</span></div>
  <div id="heard"></div>
</div>
<script>
var ANSWERS = __ANSWERS__;
var INTENTS = __INTENTS__;
__ROUTER__
var synth = window.speechSynthesis || null;
var SR = window.SpeechRecognition || window.webkitSpeechRecognition || null;
var box = document.getElementById('box'), msg = document.getElementById('msg'), heard = document.getElementById('heard');
var micBtn = document.getElementById('mic'), readBtn = document.getElementById('read'), stopBtn = document.getElementById('stop');
var rec = null, voice = null;
function say(t, cls) { msg.textContent = t; box.className = 'wrap ' + (cls || ''); }
function pickVoice() {
  if (!synth) return;
  var vs = synth.getVoices().filter(function (v) { return /^en/i.test(v.lang); });
  var pref = /(natural|premium|enhanced|google us|samantha|aaron|ava|allison|zira|aria|jenny)/i;
  voice = vs.filter(function (v) { return pref.test(v.name); })[0] || vs.filter(function (v) { return /en-US/i.test(v.lang); })[0] || vs[0] || null;
}
if (synth) { pickVoice(); synth.onvoiceschanged = pickVoice; }
function chunks(text) {
  var parts = text.match(/[^.!?]+[.!?]*/g) || [text], out = [], cur = '';
  parts.forEach(function (p) { if ((cur + p).length > 180 && cur) { out.push(cur); cur = p; } else { cur += p; } });
  if (cur.trim()) out.push(cur);
  return out;
}
function speak(text) {
  if (!synth) { say('This browser cannot speak out loud. Try Chrome, Edge or Safari.'); return; }
  synth.cancel();
  var list = chunks(text), n = 0;
  stopBtn.disabled = false; say('Reading…', 'talk');
  list.forEach(function (c, i) {
    var u = new SpeechSynthesisUtterance(c.trim());
    if (voice) u.voice = voice;
    u.lang = voice ? voice.lang : 'en-US'; u.rate = 1.0;
    u.onend = function () { n++; if (n === list.length) { stopBtn.disabled = true; say('Done. Tap the mic to ask again.'); } };
    u.onerror = function () { stopBtn.disabled = true; };
    synth.speak(u);
  });
}
function silence() { if (synth) synth.cancel(); if (rec) { try { rec.abort(); } catch (e) {} } stopBtn.disabled = true; say('Stopped.'); }
function answer(key) {
  if (key === 'stop') { silence(); return; }
  if (key && ANSWERS[key]) { speak(ANSWERS[key]); return; }
  var line = key ? 'There is nothing in that part of the brief today.'
    : 'I can read the whole brief, or one part. Try: what is today\\u2019s briefing, what drove it, or what is coming up.';
  heard.textContent = (heard.textContent ? heard.textContent + ' \\u2014 ' : '') + line; speak(line);
}
readBtn.onclick = function () { answer('all'); };
stopBtn.onclick = silence;
micBtn.onclick = function () {
  if (!SR) { say('This browser cannot listen. Use \\u201cRead my brief\\u201d, or try Chrome, Edge or Safari.'); return; }
  if (synth) synth.cancel();
  rec = new SR(); rec.lang = 'en-US'; rec.interimResults = false; rec.maxAlternatives = 1; rec.continuous = false;
  rec.onstart = function () { say('Listening\\u2026', 'live'); stopBtn.disabled = false; heard.textContent = ''; };
  rec.onresult = function (e) {
    var t = e.results[0][0].transcript; heard.textContent = 'Heard: \\u201c' + t + '\\u201d';
    answer(route(t));
  };
  rec.onerror = function (e) {
    var m = { 'not-allowed': 'The microphone is blocked. Allow it for this site in your browser, or use \\u201cRead my brief\\u201d.',
              'service-not-allowed': 'Speech recognition is blocked here. Use \\u201cRead my brief\\u201d instead.',
              'no-speech': 'I did not hear anything. Tap the mic and try again.',
              'audio-capture': 'No microphone found. Use \\u201cRead my brief\\u201d instead.',
              'network': 'Speech recognition needs an internet connection. Use \\u201cRead my brief\\u201d instead.' };
    say(m[e.error] || 'Could not listen (' + e.error + '). Use \\u201cRead my brief\\u201d instead.'); stopBtn.disabled = true;
  };
  rec.onend = function () { if (box.className.indexOf('live') >= 0) { say('Tap the mic and ask again.'); stopBtn.disabled = true; } };
  try { rec.start(); } catch (err) { say('Could not start the microphone. Use \\u201cRead my brief\\u201d.'); }
};
if (__READYFLAG__) { try { micBtn.focus(); } catch (e) {} }
if (!ANSWERS.all) { readBtn.disabled = true; micBtn.disabled = true; say('There is no brief to read yet.'); }
</script></body></html>"""

THEMES = {
    "dark": {"__TEXT__": "#e6edf7", "__MUTED__": "#9fb0c8", "__BORDER__": "#243350", "__CARD__": "#111a2e", "__ACCENT__": "#38bdf8", "__ONACCENT__": "#06101f"},
    "light": {"__TEXT__": "#0f172a", "__MUTED__": "#475569", "__BORDER__": "#c4d2e4", "__CARD__": "#ffffff", "__ACCENT__": "#0369a1", "__ONACCENT__": "#ffffff"},
}


HELLO = "Tap the mic and say &ldquo;what is today&rsquo;s briefing&rdquo;."
HELLO_READY = "Ready. Tap the mic (or press Enter) and say &ldquo;what is today&rsquo;s briefing&rdquo;."


def panel_html(ans: dict[str, str], mode: str = "dark", ready: bool = False) -> str:
    """The whole mic panel as one HTML document. ready=True (you came from the home page shortcut) makes the mic
    button pulse and take the keyboard focus. A browser still needs your tap before it will open the microphone."""
    html = PANEL.replace("__READYCLS__", " ready" if ready else "").replace("__HELLO__", HELLO_READY if ready else HELLO)
    html = html.replace("__READYFLAG__", "true" if ready else "false")
    for token, value in THEMES["light" if mode == "light" else "dark"].items():
        html = html.replace(token, value)
    html = html.replace("__ROUTER__", ROUTER_JS)
    html = html.replace("__INTENTS__", js_json(INTENTS))
    return html.replace("__ANSWERS__", js_json(ans))      # last, so text in the brief can never be mistaken for a token


def render(sections: list[Section], greeting: str = "", ready: bool = False) -> None:
    """Show the panel in the page. Never lets a voice problem break the brief itself."""
    import streamlit as st
    ans = answers(sections, greeting)
    if not ans:
        return
    try:
        try:
            show = st.components.v1.html
        except AttributeError:
            import streamlit.components.v1 as components
            show = components.html
        mode = "light" if st.context.theme.type == "light" else "dark"
        show(panel_html(ans, mode, ready), height=150)
    except Exception:
        st.caption("Voice isn't available in this browser. The written brief below is the same.")
