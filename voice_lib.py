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


# Speech and voice-picker code shared by this panel and the home-page assistant (voice_component). It expects elements with the
# ids box, msg, heard, mic, read, stop, voice, try, tour, rate, rateval, vnote.
SPEECH_JS = """var synth = window.speechSynthesis || null;
var SR = window.SpeechRecognition || window.webkitSpeechRecognition || null;
var box = document.getElementById('box'), msg = document.getElementById('msg'), heard = document.getElementById('heard');
var micBtn = document.getElementById('mic'), readBtn = document.getElementById('read'), stopBtn = document.getElementById('stop');
var rec = null, voices = [], rate = 1.0, SAMPLE = 'Your portfolio is up zero point four percent today.';
var sel = document.getElementById('voice'), tryBtn = document.getElementById('try'), tourBtn = document.getElementById('tour');
var rateEl = document.getElementById('rate'), rateVal = document.getElementById('rateval'), vnote = document.getElementById('vnote');
function say(t, cls) { msg.textContent = t; box.className = 'wrap ' + (cls || ''); }
function keep(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) {} return null; }
function quality(v) {
  return (/natural|neural|premium|siri/i.test(v.name) ? 4 : 0) + (/enhanced|online|google/i.test(v.name) ? 2 : 0) + (/en-US/i.test(v.lang) ? 1 : 0);
}
function pretty(v) { return v.name.replace(/^Microsoft /, '').replace(/ Online/, '').replace(/ - English.*$/, '').replace(/\\s+/g, ' ').trim(); }
function current() {
  var saved = keep('briefVoice'), i;
  for (i = 0; i < voices.length; i++) { if (saved && voices[i].name === saved) return voices[i]; }
  return voices[0] || null;
}
function fillList() {
  if (!synth) return;
  voices = synth.getVoices().filter(function (v) { return /^en/i.test(v.lang); });
  voices.sort(function (a, b) { return quality(b) - quality(a) || (a.name < b.name ? -1 : 1); });
  sel.innerHTML = '';
  var o = document.createElement('option'); o.value = ''; o.text = 'Automatic (best guess)'; sel.appendChild(o);
  voices.forEach(function (v) { var p = document.createElement('option'); p.value = v.name; p.text = pretty(v) + ' (' + v.lang + ')'; sel.appendChild(p); });
  var saved = keep('briefVoice');
  sel.value = voices.some(function (v) { return v.name === saved; }) ? saved : '';
  vnote.textContent = voices.length + (voices.length === 1 ? ' English voice' : ' English voices') + ' on this device, best first. '
    + 'For more natural ones: Edge has free \u201cNatural\u201d voices; on Mac or iPhone add Enhanced or Premium voices in Settings, Accessibility, Spoken Content.';
}
function setRate(r, save) { rate = Math.max(0.7, Math.min(1.4, r)); rateEl.value = rate; rateVal.textContent = rate.toFixed(2).replace(/0$/, '') + '\u00d7'; if (save) keep('briefRate', String(rate)); }
function sample(v, lead) {
  if (!synth) { say('This browser cannot speak out loud.'); return; }
  synth.cancel();
  var u = new SpeechSynthesisUtterance((lead || '') + SAMPLE);
  var use = v || current(); if (use) { u.voice = use; u.lang = use.lang; } u.rate = rate;
  synth.speak(u);
}
function tour() {
  if (!synth || !voices.length) { say('No English voices found on this device.'); return; }
  synth.cancel();
  var list = voices.slice(0, 15), n = 0;
  stopBtn.disabled = false; say('Playing ' + list.length + ' voices, best first. Pick one from the list, or tap Stop.', 'talk');
  list.forEach(function (v) {
    var u = new SpeechSynthesisUtterance(pretty(v) + '. ' + SAMPLE);
    u.voice = v; u.lang = v.lang; u.rate = rate;
    u.onend = function () { n++; if (n === list.length) { stopBtn.disabled = true; say('That was the best ' + list.length + '. Pick one from the list.'); } };
    synth.speak(u);
  });
}
if (synth) { fillList(); synth.onvoiceschanged = fillList; }
setRate(parseFloat(keep('briefRate')) || 1.0, false);
sel.onchange = function () { keep('briefVoice', sel.value); sample(current(), ''); };
rateEl.onchange = function () { setRate(parseFloat(rateEl.value), true); sample(current(), ''); };
rateEl.oninput = function () { setRate(parseFloat(rateEl.value), false); };
tryBtn.onclick = function () { sample(current(), ''); };
tourBtn.onclick = tour;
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
    var v = current();
    if (v) u.voice = v;
    u.lang = v ? v.lang : 'en-US'; u.rate = rate;
    u.onend = function () { n++; if (n === list.length) { stopBtn.disabled = true; say('Done. Tap the mic to ask again.'); } };
    u.onerror = function () { stopBtn.disabled = true; };
    synth.speak(u);
  });
}
function silence() { if (synth) synth.cancel(); if (rec) { try { rec.abort(); } catch (e) {} } stopBtn.disabled = true; say('Stopped.'); }"""


VOICEBOX_HTML = """  <details id="vbox">
    <summary>Voice and speed</summary>
    <div class="row" style="margin-top:10px">
      <label for="voice">Voice</label>
      <select id="voice"></select>
      <button id="try" type="button">Hear it</button>
      <button id="tour" type="button">Hear every voice</button>
    </div>
    <div class="row" style="margin-top:8px">
      <label for="rate">Speed</label>
      <input id="rate" type="range" min="0.7" max="1.4" step="0.05" value="1">
      <span id="rateval">1.0&times;</span>
    </div>
    <div id="vnote"></div>
  </details>"""


PANEL = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
@import url('https://fonts.googleapis.com/css2?family=Jost:wght@400;500;600&display=swap');

html,body{margin:0;background:transparent;font-family:Jost,Inter,system-ui,-apple-system,'Segoe UI',sans-serif;color:__TEXT__}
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
.live .dot{background:#d0603f;animation:p 1.1s ease-in-out infinite}
.talk .dot{background:__ACCENT__}
@keyframes p{50%{opacity:.35}}
#status{font-size:14px;line-height:1.5;color:__MUTED__;min-height:21px}
#heard{font-size:13px;color:__MUTED__}
summary{cursor:pointer;font-size:14px;font-weight:600;min-height:28px}
label{font-size:14px;color:__MUTED__}
select{font:inherit;min-height:44px;max-width:100%;border-radius:10px;border:1px solid __BORDER__;background:transparent;color:__TEXT__;padding:0 10px}
select option{color:#000}
input[type=range]{accent-color:__ACCENT__;min-height:44px;width:160px}
#vnote{font-size:12px;line-height:1.5;color:__MUTED__;margin-top:8px}
@media (prefers-reduced-motion:reduce){.live .dot,button.ready{animation:none}}
</style></head><body>
<div class="wrap" id="box">
  <div class="row">
    <button class="primary__READYCLS__" id="mic" type="button" aria-label="Ask out loud">Tap and ask</button>
    <button id="read" type="button">Read my brief</button>
    <button id="stop" type="button" disabled>Stop</button>
  </div>
__VOICEBOX__
  <div id="status" role="status" aria-live="polite"><span class="dot"></span><span id="msg">__HELLO__</span></div>
  <div id="heard"></div>
</div>
<script>
var ANSWERS = __ANSWERS__;
var INTENTS = __INTENTS__;
__ROUTER__
__SPEECH__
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
    "dark": {"__TEXT__": "#f2e8d5", "__MUTED__": "#b9ab92", "__BORDER__": "#3a3122", "__CARD__": "#17120b", "__ACCENT__": "#d4a85a", "__ONACCENT__": "#0c0a07"},
    "light": {"__TEXT__": "#1c1a16", "__MUTED__": "#5e594e", "__BORDER__": "#ddd5c4", "__CARD__": "#fffdf8", "__ACCENT__": "#7a5a1c", "__ONACCENT__": "#fffdf8"},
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
    html = html.replace("__ROUTER__", ROUTER_JS).replace("__SPEECH__", SPEECH_JS).replace("__VOICEBOX__", VOICEBOX_HTML)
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
        show(panel_html(ans, mode, ready), height=190)
    except Exception:
        st.caption("Voice isn't available in this browser. The written brief below is the same.")
