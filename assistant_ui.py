"""
The "ask your dashboard" box on the home page: a microphone, a text box, and the answer, spoken and written.

It is a small custom Streamlit component (plain HTML, no build step) because the page has to hear the question in the
browser, hand it to Python, and then speak the answer back from the same frame. A browser only lets a page speak after
you have tapped something inside it, which is why the mic lives in the component and the answer is spoken from there.

Flow, one question:
  1. You tap the mic (or type). The component sends {id, q} to Python.
  2. handle() answers it with assistant_lib and stores the reply in session state; the page re-runs once.
  3. On that re-run the reply goes back to the component with speak=True, once. It shows the text and says it out loud.

If the component cannot load for any reason, render() falls back to a plain text box that shows the same answers.
"""

from __future__ import annotations

import hashlib
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import assistant_lib as al
import voice_lib as vl

MAX_QUESTION = 300
REPLY_TTL = 600        # seconds a reply stays on screen after you leave and come back; numbers go stale quickly
CHIPS = ["What's my biggest driver today?", "How's the market?", "What are my expected dividends?", "How many shares of NVDA do I own?",
         "Give me today's briefing"]

COMPONENT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
@import url('https://fonts.googleapis.com/css2?family=Jost:wght@400;500;600&display=swap');

:root{--text:#f2e8d5;--muted:#b9ab92;--border:#3a3122;--card:#17120b;--accent:#d4a85a;--onaccent:#0c0a07}
html,body{margin:0;background:transparent;font-family:Jost,Inter,system-ui,-apple-system,'Segoe UI',sans-serif;color:var(--text)}
.wrap{border:1px solid var(--border);border-radius:12px;padding:14px 16px;background:var(--card);display:flex;flex-direction:column;gap:10px}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
button{font:inherit;font-weight:600;min-height:44px;padding:0 16px;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer}
button.primary{background:var(--accent);color:var(--onaccent);border-color:var(--accent)}
button.chip{font-weight:500;font-size:13px;min-height:36px;padding:0 12px;color:var(--muted)}
button:hover{border-color:var(--accent)}
button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button[disabled]{opacity:.5;cursor:default}
input[type=text]{font:inherit;flex:1 1 220px;min-width:0;min-height:44px;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);padding:0 12px}
.dot{width:10px;height:10px;border-radius:50%;background:var(--muted);display:inline-block;margin-right:8px}
.live .dot{background:#d0603f;animation:p 1.1s ease-in-out infinite}
.talk .dot{background:var(--accent)}
@keyframes p{50%{opacity:.35}}
#asked{font-size:13px;color:var(--muted)}
#reply{font-size:16px;line-height:1.6;white-space:pre-wrap}
#status{font-size:14px;line-height:1.5;color:var(--muted);min-height:21px}
#heard{font-size:13px;color:var(--muted)}
summary{cursor:pointer;font-size:14px;font-weight:600;min-height:28px}
label{font-size:14px;color:var(--muted)}
select{font:inherit;min-height:44px;max-width:100%;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);padding:0 10px}
select option{color:#000}
input[type=range]{accent-color:var(--accent);min-height:44px;width:160px}
#vnote{font-size:12px;line-height:1.5;color:var(--muted);margin-top:8px}
@media (prefers-reduced-motion:reduce){.live .dot{animation:none}}
</style></head><body>
<div class="wrap" id="box">
  <div class="row">
    <button class="primary" id="mic" type="button" aria-label="Ask out loud">Tap and ask</button>
    <input type="text" id="q" maxlength="300" autocomplete="off" placeholder="Or type a question, like: what is my biggest driver?" aria-label="Type a question">
    <button id="ask" type="button">Ask</button>
    <button id="stop" type="button" disabled>Stop</button>
  </div>
  <div class="row" id="chips" aria-label="Example questions"></div>
  <div id="asked"></div>
  <div id="reply" aria-live="polite"></div>
  <div class="row"><button id="read" type="button" disabled>Read it again</button></div>
  __VOICEBOX__
  <div id="status" role="status" aria-live="polite"><span class="dot"></span><span id="msg">Tap the mic or type a question. I can talk about your portfolio, the market and your dividends.</span></div>
  <div id="heard"></div>
</div>
<script>
__SPEECH__
var qEl = document.getElementById('q'), askBtn = document.getElementById('ask'), chipsEl = document.getElementById('chips');
var askedEl = document.getElementById('asked'), replyEl = document.getElementById('reply');
var lastId = null, lastSpoken = '', chipsBuilt = false;
function post(type, data) { var m = { isStreamlitMessage: true, type: type }; for (var k in data) m[k] = data[k]; window.parent.postMessage(m, '*'); }
function fit() { post('streamlit:setFrameHeight', { height: Math.ceil(document.documentElement.getBoundingClientRect().height) + 4 }); }
function theme(t) { if (!t) return; for (var k in t) document.documentElement.style.setProperty('--' + k, t[k]); }
function ask(text) {
  text = String(text || '').trim().slice(0, 300);
  if (!text) { say('Type or say a question first.'); return; }
  if (synth) {
    synth.cancel();
    try { synth.speak(new SpeechSynthesisUtterance('')); } catch (e) {}   // Safari only lets a page speak if speech starts inside the tap
  }
  var id = 'q' + Date.now() + Math.random().toString(36).slice(2, 6);
  askedEl.textContent = 'You asked: ' + text; replyEl.textContent = ''; readBtn.disabled = true;
  say('Looking that up\\u2026', 'talk'); stopBtn.disabled = false;
  post('streamlit:setComponentValue', { value: { id: id, q: text }, dataType: 'json' });
  fit();
}
function show(a) {
  askedEl.textContent = a.q ? 'You asked: ' + a.q : '';
  replyEl.textContent = a.text; lastSpoken = a.spoken || a.text; readBtn.disabled = false;
  lastId = a.id;
  if (a.speak) speak(lastSpoken); else { stopBtn.disabled = true; say('Tap the mic or type to ask more.'); }
  fit();
}
function chips(list) {
  if (chipsBuilt || !list) return; chipsBuilt = true;
  list.forEach(function (t) {
    var b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.textContent = t;
    b.onclick = function () { qEl.value = ''; ask(t); }; chipsEl.appendChild(b);
  });
}
window.addEventListener('message', function (e) {
  var d = e.data; if (!d || d.type !== 'streamlit:render') return;
  var args = d.args || {};
  theme(args.theme); chips(args.chips);
  if (args.answer && args.answer.id !== lastId) show(args.answer);
  fit();
});
askBtn.onclick = function () { var t = qEl.value; qEl.value = ''; ask(t); };
qEl.onkeydown = function (e) { if (e.key === 'Enter') { var t = qEl.value; qEl.value = ''; ask(t); } };
readBtn.onclick = function () { speak(lastSpoken); };
stopBtn.onclick = silence;
micBtn.onclick = function () {
  if (!SR) { say('This browser cannot listen. Type your question instead, or try Chrome, Edge or Safari.'); return; }
  if (synth) synth.cancel();
  rec = new SR(); rec.lang = 'en-US'; rec.interimResults = false; rec.maxAlternatives = 1; rec.continuous = false;
  rec.onstart = function () { say('Listening\\u2026', 'live'); stopBtn.disabled = false; heard.textContent = ''; };
  rec.onresult = function (e) { var t = e.results[0][0].transcript; heard.textContent = 'Heard: \\u201c' + t + '\\u201d'; ask(t); };
  rec.onerror = function (e) {
    var m = { 'not-allowed': 'The microphone is blocked. Allow it for this site in your browser, or type your question.',
              'service-not-allowed': 'Speech recognition is blocked here. Type your question instead.',
              'no-speech': 'I did not hear anything. Tap the mic and try again.',
              'audio-capture': 'No microphone found. Type your question instead.',
              'network': 'Speech recognition needs an internet connection. Type your question instead.' };
    say(m[e.error] || 'Could not listen (' + e.error + '). Type your question instead.'); stopBtn.disabled = true;
  };
  rec.onend = function () { if (box.className.indexOf('live') >= 0) { say('Tap the mic and ask again.'); stopBtn.disabled = true; } };
  try { rec.start(); } catch (err) { say('Could not start the microphone. Type your question instead.'); }
};
post('streamlit:componentReady', { apiVersion: 1 });
fit();
</script></body></html>"""


def component_html() -> str:
    """The component page with the shared speech code filled in."""
    return COMPONENT.replace("__VOICEBOX__", vl.VOICEBOX_HTML).replace("__SPEECH__", vl.SPEECH_JS)


def component_dir() -> str:
    """A folder holding index.html, named by a hash of its content so a redeploy can never serve a stale copy."""
    html = component_html()
    d = Path(tempfile.gettempdir()) / ("ix_assistant_" + hashlib.sha256(html.encode("utf-8")).hexdigest()[:12])
    f = d / "index.html"
    if not f.exists() or f.read_text(encoding="utf-8") != html:
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(html, encoding="utf-8")
    return str(d)


def theme_args(mode: str) -> dict:
    t = vl.THEMES["light" if mode == "light" else "dark"]
    names = {"__TEXT__": "text", "__MUTED__": "muted", "__BORDER__": "border", "__CARD__": "card", "__ACCENT__": "accent", "__ONACCENT__": "onaccent"}
    return {names[k]: v for k, v in t.items()}


def handle(value: Any, seen: str | None, make_ctx: Callable[[], Any]) -> dict | None:
    """What the component sent -> a reply to show, or None when there is nothing new. Never raises.

    `make_ctx` is only called when a question really arrived, so an idle page loads nothing extra."""
    if not isinstance(value, dict):
        return None
    qid, q = value.get("id"), value.get("q")
    if not isinstance(qid, str) or not isinstance(q, str) or not qid or len(qid) > 64 or qid == seen:
        return None
    q = q.strip()[:MAX_QUESTION]
    try:
        r = al.ask(q, make_ctx())
        text, spoken = r.text, r.spoken
    except Exception:  # noqa: BLE001 — the box must never take the page down
        text = spoken = "Something went wrong while I looked that up. Try asking again."
    return {"id": qid, "q": q, "text": text, "spoken": spoken, "ts": time.time()}


def payload(reply: dict | None, speak: bool) -> dict | None:
    return None if not reply else {**reply, "speak": bool(speak)}


_COMPONENT: tuple | None = None


def _component(st):
    """The declared component, made once per process. Uses st.components.v1 like the rest of the app (fails soft on odd builds)."""
    global _COMPONENT
    try:
        declare = st.components.v1.declare_component
    except AttributeError:
        import streamlit.components.v1 as components
        declare = components.declare_component
    if _COMPONENT is None or _COMPONENT[0] is not declare:
        _COMPONENT = (declare, declare("ix_assistant", path=component_dir()))
    return _COMPONENT[1]


def render(make_ctx: Callable[[], Any], mode: str = "dark") -> None:
    """Draw the box and answer anything asked since the last run. Falls back to a text box if the component fails."""
    import streamlit as st
    ss = st.session_state
    try:
        comp = _component(st)
        reply = ss.get("asst_reply")
        if reply is not None and time.time() - reply.get("ts", 0) > REPLY_TTL:
            ss.pop("asst_reply", None)
            reply = None
        speak = reply is not None and ss.pop("asst_speak", None) == reply["id"]
        value = comp(theme=theme_args(mode), chips=CHIPS, answer=payload(reply, speak), key="assistant", default=None)
    except Exception:  # noqa: BLE001
        _fallback(make_ctx)
        return
    new = handle(value, ss.get("asst_seen"), make_ctx)
    if new:
        ss["asst_seen"] = new["id"]
        ss["asst_reply"] = new
        ss["asst_speak"] = new["id"]
        st.rerun()


def _fallback(make_ctx: Callable[[], Any]) -> None:
    import streamlit as st
    st.caption("Voice isn't available here, so type your question instead.")
    with st.form("asst_form", clear_on_submit=True, border=False):
        q = st.text_input("Ask your dashboard", placeholder="what is my biggest driver today?")
        sent = st.form_submit_button("Ask")
    if sent and q.strip():
        r = handle({"id": "form", "q": q}, None, make_ctx)
        if r:
            st.session_state["asst_text"] = r["text"]
    if st.session_state.get("asst_text"):
        st.markdown(st.session_state["asst_text"].replace("$", "\\$"))
