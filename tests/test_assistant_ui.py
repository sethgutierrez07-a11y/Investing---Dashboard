"""The home-page assistant component: its browser JavaScript (run under node with a fake DOM) and the Python that serves it."""
import json
import re
import shutil
import subprocess

import pytest

import assistant_ui as au
import voice_lib as vl

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
const vm = require('vm');
const html = require('fs').readFileSync(0, 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const spoken = [], els = {}, utts = [], posts = [], styles = {};
let handler = null;
const mk = id => (els[id] = { id, textContent: '', className: '', disabled: false, onclick: null, onkeydown: null, value: '', children: [], focus() {},
  appendChild(c) { this.children.push(c); }, set innerHTML(v) { this.children = []; }, get innerHTML() { return ''; } });
['box','msg','heard','mic','read','stop','voice','try','tour','rate','rateval','vnote','q','ask','chips','asked','reply'].forEach(mk);
els.rate.value = '1';
let rec = null, cancelled = 0;
class Utt { constructor(t) { this.text = t; } }
class Rec { constructor() { rec = this; } start() { this.onstart && this.onstart(); } abort() {} }
const synth = { speak: u => { spoken.push(u.text); utts.push(u); }, cancel: () => { cancelled++; }, getVoices: () => [] };
const store = { data: {}, getItem(k) { return k in this.data ? this.data[k] : null; }, setItem(k, v) { this.data[k] = String(v); } };
const win = { speechSynthesis: synth, SpeechRecognition: process.env.NOMIC ? undefined : Rec,
  parent: { postMessage: (m) => posts.push(m) }, addEventListener: (t, f) => { if (t === 'message') handler = f; } };
const doc = { getElementById: id => els[id] || mk(id), createElement: t => ({ tag: t, value: '', text: '', textContent: '', className: '', onclick: null }),
  documentElement: { style: { setProperty: (k, v) => { styles[k] = v; } }, getBoundingClientRect: () => ({ height: 321.2 }) } };
const ctx = { window: win, document: doc, SpeechSynthesisUtterance: Utt, localStorage: store, console, Date, Math };
vm.createContext(ctx);
vm.runInContext(script, ctx);
const render = args => handler({ data: { type: 'streamlit:render', args } });
const out = {};
const steps = JSON.parse(process.env.STEPS);
for (const s of steps) {
  if (s.render) render(s.render);
  if (s.type !== undefined) { els.q.value = s.type; }
  if (s.click) els[s.click].onclick();
  if (s.chip !== undefined) els.chips.children[s.chip].onclick();
  if (s.enter) els.q.onkeydown({ key: 'Enter' });
  if (s.key) els.q.onkeydown({ key: s.key });
  if (s.hear) { els.mic.onclick(); rec.onresult({ results: [[{ transcript: s.hear }]] }); }
  if (s.error) { els.mic.onclick(); rec.onerror({ error: s.error }); }
  if (s.finish) utts.forEach(u => u.onend());
  if (s.mark) out[s.mark] = { spoken: spoken.slice(), posts: posts.length, reply: els.reply.textContent, asked: els.asked.textContent, msg: els.msg.textContent,
    readDisabled: els.read.disabled, stopDisabled: els.stop.disabled, q: els.q.value, cancelled };
}
out.posts = posts; out.styles = styles; out.chips = els.chips.children.map(c => c.textContent); out.msg = els.msg.textContent;
console.log(JSON.stringify(out));
"""


def run(steps, nomic=False):
    env = {"STEPS": json.dumps(steps), "PATH": "/usr/bin:/bin:/usr/local/bin"}
    if nomic:
        env["NOMIC"] = "1"
    r = subprocess.run([NODE, "-e", HARNESS], input=au.component_html(), capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def values(out):
    return [p["value"] for p in out["posts"] if p["type"] == "streamlit:setComponentValue"]


ANS = {"id": "a1", "q": "how's the market", "text": "The S&P 500 is up 0.4%.", "spoken": "The S and P 500 is up 0.4 percent.", "speak": True}


@needs_node
def test_announces_ready_and_sizes_itself():
    out = run([{}])
    types = [p["type"] for p in out["posts"]]
    assert types[0] == "streamlit:componentReady" and out["posts"][0]["apiVersion"] == 1
    assert any(p["type"] == "streamlit:setFrameHeight" and p["height"] == 326 for p in out["posts"])


@needs_node
def test_typed_question_is_sent_once_and_clears_the_box():
    out = run([{"type": "what is my biggest driver", "click": "ask", "mark": "m"}])
    v = values(out)
    assert len(v) == 1 and v[0]["q"] == "what is my biggest driver" and re.fullmatch(r"q[0-9a-z]+", v[0]["id"])
    assert out["m"]["asked"] == "You asked: what is my biggest driver"
    assert out["m"]["q"] == ""
    assert out["m"]["msg"].startswith("Looking that up")


@needs_node
def test_enter_key_asks_and_blank_does_not():
    out = run([{"type": "  ", "enter": True, "mark": "blank"}, {"type": "how is the market", "enter": True}])
    assert [v["q"] for v in values(out)] == ["how is the market"]
    assert "first" in out["blank"]["msg"]


@needs_node
def test_asking_primes_speech_inside_the_tap_for_safari():
    out = run([{"type": "how is the market", "click": "ask", "mark": "m"}])
    assert out["m"]["spoken"] == [""] and out["m"]["cancelled"] >= 1          # one silent utterance, started during the tap


@needs_node
def test_other_keys_do_not_ask():
    out = run([{"type": "how is the market", "key": "a"}, {"key": "Shift"}, {"key": "Tab"}])
    assert values(out) == []


@needs_node
def test_question_is_capped_at_300_characters():
    out = run([{"type": "a" * 500, "click": "ask"}])
    assert len(values(out)[0]["q"]) == 300


@needs_node
def test_reply_is_shown_and_spoken_once():
    out = run([{"render": {"answer": ANS}, "mark": "first"}, {"render": {"answer": ANS}, "mark": "again"}])
    assert out["first"]["reply"] == ANS["text"] and out["first"]["spoken"] == [ANS["spoken"]]
    assert out["again"]["spoken"] == [ANS["spoken"]]            # a re-render of the same answer says nothing more
    assert out["first"]["readDisabled"] is False


@needs_node
def test_old_reply_is_shown_but_not_spoken():
    out = run([{"render": {"answer": {**ANS, "speak": False}}, "mark": "m"}])
    assert out["m"]["reply"] == ANS["text"] and out["m"]["spoken"] == []


@needs_node
def test_new_reply_after_a_question_is_spoken_and_read_again_repeats_it():
    out = run([{"render": {"answer": ANS}}, {"render": {"answer": {**ANS, "id": "a2", "spoken": "Second."}}, "mark": "second"},
               {"click": "read", "mark": "again"}])
    assert out["second"]["spoken"][-1] == "Second." and out["again"]["spoken"][-1] == "Second."


@needs_node
def test_text_is_never_treated_as_html():
    evil = {**ANS, "text": "<img src=x onerror=alert(1)>", "spoken": "x"}
    assert "innerHTML" not in au.COMPONENT.replace("set innerHTML", "")
    out = run([{"render": {"answer": evil}, "mark": "m"}])
    assert out["m"]["reply"] == "<img src=x onerror=alert(1)>"


@needs_node
def test_mic_result_is_sent_as_a_question():
    out = run([{"hear": "how many shares of nvidia do I own", "mark": "m"}])
    assert [v["q"] for v in values(out)] == ["how many shares of nvidia do I own"]
    assert out["m"]["asked"].endswith("nvidia do I own")


@needs_node
def test_mic_errors_point_to_typing():
    for err in ("not-allowed", "network", "audio-capture", "service-not-allowed", "something-odd"):
        assert "type your question" in run([{"error": err}])["msg"].lower()
    assert "try again" in run([{"error": "no-speech"}])["msg"].lower()


@needs_node
def test_no_microphone_support_says_to_type():
    out = run([{"click": "mic", "mark": "m"}], nomic=True)
    assert "Type your question" in out["m"]["msg"]


@needs_node
def test_chips_are_built_once_and_ask_their_question():
    out = run([{"render": {"chips": ["One?", "Two?"]}}, {"render": {"chips": ["One?", "Two?"]}}, {"chip": 1}])
    assert out["chips"] == ["One?", "Two?"]
    assert [v["q"] for v in values(out)] == ["Two?"]


@needs_node
def test_theme_colors_are_applied():
    out = run([{"render": {"theme": au.theme_args("light")}}])
    assert out["styles"]["--accent"] == "#0369a1" and out["styles"]["--card"] == "#ffffff"


@needs_node
def test_stop_cancels_speech():
    out = run([{"render": {"answer": ANS}}, {"click": "stop", "mark": "m"}])
    assert out["m"]["cancelled"] >= 2 and out["m"]["stopDisabled"] is True


# ---------------------------------------------------------------- python side
def test_component_page_shares_the_brief_panels_speech_code():
    html = au.component_html()
    assert vl.SPEECH_JS in html and vl.VOICEBOX_HTML in html
    assert "__SPEECH__" not in html and "__VOICEBOX__" not in html
    assert 'id="voice"' in html and "briefVoice" in html


def test_component_dir_is_content_addressed_and_idempotent():
    d1, d2 = au.component_dir(), au.component_dir()
    assert d1 == d2 and re.search(r"ix_assistant_[0-9a-f]{12}$", d1)
    assert open(d1 + "/index.html", encoding="utf-8").read() == au.component_html()


def test_theme_args_cover_every_css_variable_used():
    used = set(re.findall(r"var\(--([a-z]+)\)", au.COMPONENT))
    assert used <= set(au.theme_args("dark")) and used <= set(au.theme_args("light"))


class FakeCtx:
    unlocked = False
    watch: list = []
    def merged(self): return None
    def quote(self, s): return None
    def market(self): return {"idx": {"S&P 500": {"1D": 0.004}}, "sp": None, "vix": None, "ten": None, "latest": None}


def test_handle_answers_new_questions_only():
    made = []
    def ctx():
        made.append(1)
        return FakeCtx()
    r = au.handle({"id": "q1", "q": "how's the s&p"}, None, ctx)
    assert r["id"] == "q1" and "S&P 500" in r["text"] and r["q"] == "how's the s&p" and len(made) == 1
    assert au.handle({"id": "q1", "q": "how's the s&p"}, "q1", ctx) is None and len(made) == 1     # already answered
    for bad in (None, "x", {}, {"id": "", "q": "x"}, {"id": "a" * 65, "q": "x"}, {"id": 5, "q": "x"}, {"id": "q2", "q": 7}):
        assert au.handle(bad, None, ctx) is None


def test_handle_survives_a_broken_context_and_caps_length():
    def boom():
        raise RuntimeError("no")
    r = au.handle({"id": "q1", "q": "x" * 1000}, None, boom)
    assert "went wrong" in r["text"] and len(r["q"]) == au.MAX_QUESTION


def test_payload_flags_speech_only_when_asked():
    assert au.payload(None, True) is None
    assert au.payload({"id": "a"}, True) == {"id": "a", "speak": True} and au.payload({"id": "a"}, False)["speak"] is False


# ---------------------------------------------------------------- the Streamlit handoff (mocked Streamlit)
def fake_st(component_value=None, session=None, declare_error=None):
    from unittest.mock import MagicMock
    st = MagicMock(name="streamlit")
    st.session_state = {} if session is None else session
    comp = MagicMock(return_value=component_value)
    if declare_error:
        st.components.v1.declare_component.side_effect = declare_error
    else:
        st.components.v1.declare_component.return_value = comp
    st.form_submit_button.return_value = False
    return st, comp


def render_with(st, ctx=FakeCtx):
    import sys
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    au._COMPONENT = None
    try:
        au.render(ctx, "dark")
    finally:
        sys.modules["streamlit"] = saved


def test_idle_page_registers_the_component_and_asks_nothing():
    made = []
    st, comp = fake_st(None)
    render_with(st, lambda: made.append(1) or FakeCtx())
    name, = st.components.v1.declare_component.call_args.args
    assert name == "ix_assistant" and st.components.v1.declare_component.call_args.kwargs["path"] == au.component_dir()
    kw = comp.call_args.kwargs
    assert kw["answer"] is None and kw["key"] == "assistant" and kw["chips"] == au.CHIPS and kw["theme"] == au.theme_args("dark")
    assert not st.rerun.called and made == [] and not st.form.called


def test_a_question_is_answered_then_the_page_reruns_once_and_the_reply_is_spoken_once():
    ss = {}
    st, comp = fake_st({"id": "q1", "q": "how's the s&p"}, ss)
    render_with(st)
    assert st.rerun.call_count == 1 and ss["asst_seen"] == "q1" and ss["asst_reply"]["id"] == "q1" and "S&P 500" in ss["asst_reply"]["text"]
    # the re-run: the component still reports q1, which must not be answered again, and is told to speak
    st2, comp2 = fake_st({"id": "q1", "q": "how's the s&p"}, ss)
    render_with(st2)
    assert not st2.rerun.called
    ans = comp2.call_args.kwargs["answer"]
    assert ans["id"] == "q1" and ans["speak"] is True and "S&P 500" in ans["text"]
    # any later run still shows the reply but stays quiet
    st3, comp3 = fake_st({"id": "q1", "q": "how's the s&p"}, ss)
    render_with(st3)
    ans = comp3.call_args.kwargs["answer"]
    assert ans["id"] == "q1" and ans["speak"] is False and not st3.rerun.called


def test_second_question_gets_its_own_reply():
    ss = {"asst_seen": "q1", "asst_reply": {"id": "q1", "q": "x", "text": "old", "spoken": "old"}}
    st, _ = fake_st({"id": "q2", "q": "how's the market"}, ss)
    render_with(st)
    assert ss["asst_seen"] == "q2" and ss["asst_reply"]["id"] == "q2" and ss["asst_speak"] == "q2" and st.rerun.call_count == 1


def test_component_failure_falls_back_to_a_text_box():
    st, _ = fake_st(declare_error=RuntimeError("no component"))
    render_with(st)
    assert st.form.called and st.text_input.called and not st.rerun.called


def test_fallback_answers_a_typed_question_and_escapes_dollar_signs():
    st, _ = fake_st(declare_error=RuntimeError("x"))
    st.text_input.return_value = "how's the market"
    st.form_submit_button.return_value = True
    render_with(st)
    assert "S&P 500" in st.session_state["asst_text"]
    st.session_state["asst_text"] = "costs $5 and $6"
    st.form_submit_button.return_value = False
    render_with(st)
    assert st.markdown.call_args.args[0] == "costs \\$5 and \\$6"


def test_old_replies_expire_but_fresh_ones_stay(monkeypatch):
    import time as _t
    now = 1_000_000.0
    monkeypatch.setattr(au.time, "time", lambda: now)
    reply = {"id": "q1", "q": "x", "text": "old", "spoken": "old", "ts": now - au.REPLY_TTL - 1}
    ss = {"asst_reply": dict(reply), "asst_seen": "q1"}
    st, comp = fake_st(None, ss)
    render_with(st)
    assert comp.call_args.kwargs["answer"] is None and "asst_reply" not in ss
    ss2 = {"asst_reply": {**reply, "ts": now - 5}, "asst_seen": "q1"}
    st2, comp2 = fake_st(None, ss2)
    render_with(st2)
    assert comp2.call_args.kwargs["answer"]["text"] == "old"


def test_replies_are_stamped(monkeypatch):
    monkeypatch.setattr(au.time, "time", lambda: 42.0)
    assert au.handle({"id": "q1", "q": "how's the s&p"}, None, FakeCtx)["ts"] == 42.0
