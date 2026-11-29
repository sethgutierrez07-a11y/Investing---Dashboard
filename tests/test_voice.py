"""
Voice panel checks. The matcher and the panel script are run for real under node (skipped if node is missing),
with a stand-in browser: a fake speaker that records what it was told to say, and a fake microphone that "hears" text.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import voice_lib as vl  # noqa: E402

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")

SECTIONS = [
    ("Bottom line", ["Your portfolio is **+0.41%** today, ahead of the S&P 500 (+0.22%).", "VOO added +0.12 pp."]),
    ("What drove it", ["AAPL fell -2.3% vs. the market, a -0.18 pp drag."]),
    ("Coming up", ["AAPL reports earnings in 3 days, 16% of your invested money."]),
]


# ---------------------------------------------------------------- speech text
def test_speakable_spells_out_symbols_and_drops_markdown():
    assert vl.speakable("**+0.41%** today") == "plus 0.41 percent today"
    assert vl.speakable("a -0.18 pp drag") == "a minus 0.18 percentage points drag"
    assert vl.speakable("fell −2.3% vs. the market") == "fell minus 2.3 percent versus the market"
    assert vl.speakable("up ▲ 3 · down ▼ 2") == "up up 3, down down 2"
    assert vl.speakable("`VOO` | AAPL") == "VOO, AAPL"
    assert vl.speakable(None) == "" and vl.speakable("  ") == ""


def test_dashes_inside_words_and_ranges_are_left_alone():
    assert vl.speakable("Nov 3-5 and well-known and 10-K") == "Nov 3-5 and well-known and 10-K"
    assert vl.speakable("S&P 500 at 6,100.5") == "S&P 500 at 6,100.5"


def test_answers_has_the_whole_brief_and_each_section():
    a = vl.answers(SECTIONS, "Good evening, Seth. Here is your brief.")
    assert set(a) == {"all", "bottom", "drove", "coming"}
    assert a["all"].startswith("Good evening, Seth. Here is your brief. Bottom line.")
    assert "What drove it." in a["all"] and "Coming up." in a["all"]
    assert a["bottom"] == "Your portfolio is plus 0.41 percent today, ahead of the S&P 500 (plus 0.22 percent). VOO added plus 0.12 percentage points."
    assert "Bottom line." not in a["bottom"]                    # a single section does not repeat its own title
    assert "*" not in a["all"] and "%" not in a["all"] and " pp" not in a["all"]


def test_answers_skips_empty_sections_and_unknown_titles_stay_in_the_whole_only():
    a = vl.answers([("Bottom line", []), ("Something new", ["Fresh news."]), ("Coming up", ["  "])], "Hi.")
    assert set(a) == {"all"} and "Something new. Fresh news." in a["all"]
    assert vl.answers([], "Hi.") == {} and vl.answers([("Bottom line", [])], "Hi.") == {}


def test_section_titles_match_what_the_brief_writer_really_uses():
    import brief_text as bt
    src = Path(bt.__file__).read_text()
    for title in vl.SECTION_KEYS:
        assert f'("{title}"' in src, title


# ---------------------------------------------------------------- the page-safe embedding
def test_hostile_headline_cannot_break_out_of_the_script():
    evil = ["</script><img src=x onerror=alert(1)>", "a & b <b>c</b>", "line break"]
    html = vl.panel_html(vl.answers([("Bottom line", evil)], "Hi."))
    assert "</script><img" not in html and "<b>c</b>" not in html and "onerror=alert(1)>" not in html
    assert html.count("</script>") == 1 and html.count("<script>") == 1
    assert " " not in html
    data = re.search(r"var ANSWERS = (.*?);\nvar INTENTS", html, re.S).group(1)
    assert not any(ch in data for ch in "<>&")                       # not one raw markup character reaches the page
    assert "</script>" in json.loads(data)["bottom"] and "<b>c</b>" in json.loads(data)["bottom"]    # and it still reads back intact


def test_text_that_looks_like_a_template_token_is_not_substituted():
    html = vl.panel_html({"all": "__ROUTER__ and __INTENTS__ and __TEXT__"})
    assert html.count("function route(") == 1 and "__ROUTER__ and __INTENTS__ and __TEXT__" in html


def test_panel_follows_the_theme_and_has_no_leftover_tokens():
    d, l = vl.panel_html({"all": "x"}, "dark"), vl.panel_html({"all": "x"}, "light")
    assert "#38bdf8" in d and "#0369a1" in l and d != l and vl.panel_html({"all": "x"}, "??") == d
    for h in (d, l):
        assert not re.search(r"__[A-Z]+__", h.replace("__ANSWERS__", ""))
        assert 'aria-live="polite"' in h and 'aria-label="Ask out loud"' in h and "prefers-reduced-motion" in h


def test_intents_are_well_formed():
    keys = [i["key"] for i in vl.INTENTS]
    assert keys[0] == "stop" and keys[-1] == "all" and len(keys) == len(set(keys))
    assert set(vl.SECTION_KEYS.values()) <= set(keys)
    assert all(i["words"] and all(w == w.lower() for w in i["words"]) for i in vl.INTENTS)


# ---------------------------------------------------------------- the matcher, run under node
def route_all(phrases):
    js = f"var INTENTS = {vl.js_json(vl.INTENTS)};\n{vl.ROUTER_JS}\nconsole.log(JSON.stringify({vl.js_json(phrases)}.map(route)));"
    return json.loads(subprocess.run([NODE, "-e", js], capture_output=True, text=True, check=True).stdout)


@needs_node
def test_what_you_would_actually_say_picks_the_right_part():
    cases = {
        "what is today's briefing": "all", "What is todays briefing?": "all", "give me the brief": "all", "catch me up": "all",
        "what happened today": "all", "any news": "all", "summarize my day": "all",
        "what drove it": "drove", "why did my portfolio move": "drove", "what were the biggest movers": "drove",
        "what's coming up": "coming", "any earnings this week": "coming", "what's on the calendar": "coming",
        "what do analysts say": "analysts", "any new filings": "filings",
        "what's worth a closer look": "worth", "anything i should watch": "worth",
        "what's the bottom line": "bottom", "how am i doing": "bottom", "how is my portfolio": "bottom",
        "stop": "stop", "be quiet": "stop", "okay that's enough": "stop",
        "tell me a joke": None, "": None, "second guess": None, "briefcase": None,
    }
    got = route_all(list(cases))
    assert dict(zip(cases, got)) == cases


@needs_node
def test_stop_beats_everything_and_sections_beat_the_catch_all():
    got = route_all(["stop the briefing", "bottom line of the briefing", "briefing on what is coming up"])
    assert got == ["stop", "bottom", "coming"]


# ---------------------------------------------------------------- the whole panel script, with a stand-in browser
HARNESS = r"""
const vm = require('vm');
const html = require('fs').readFileSync(0, 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const spoken = [], els = {};
let focusedId = null;
const mk = id => (els[id] = { id, textContent: '', className: '', disabled: false, onclick: null, focus() { focusedId = id; } });
const doc = { getElementById: id => els[id] || mk(id) };
['box','msg','heard','mic','read','stop'].forEach(mk);
let rec = null, cancelled = 0, startCalls = 0, listenWith = null;
class Utt { constructor(t) { this.text = t; } }
class Rec { constructor() { rec = this; } start() { startCalls++; this.onstart && this.onstart(); } abort() {} }
const utts = [];
const synth = { speak: u => { spoken.push(u.text); utts.push(u); }, cancel: () => { cancelled++; }, getVoices: () => [] };
const win = { speechSynthesis: synth, SpeechRecognition: process.env.NOMIC ? undefined : Rec };
const ctx = { window: win, document: doc, SpeechSynthesisUtterance: Utt, console };
vm.createContext(ctx);
vm.runInContext(script, ctx);
const out = {};
const hear = t => { els.mic.onclick(); rec.onresult({ results: [[{ transcript: t }]] }); };
const steps = JSON.parse(process.env.STEPS);
for (const s of steps) {
  if (s.say) { spoken.length = 0; hear(s.say); out[s.say] = spoken.slice(); }
  if (s.click) { spoken.length = 0; utts.length = 0; els[s.click].onclick(); out[s.click] = spoken.slice(); }
  if (s.finish) { const before = els.msg.textContent, stopBefore = els.stop.disabled; utts.forEach(u => u.onend()); out.finish = { before, stopBefore, after: els.msg.textContent, stopAfter: els.stop.disabled }; }
  if (s.error) { els.mic.onclick(); rec.onerror({ error: s.error }); out['err:' + s.error] = els.msg.textContent; }
}
out.state = { focused: focusedId, msg: els.msg.textContent, heard: els.heard.textContent, readDisabled: els.read.disabled, micDisabled: els.mic.disabled, startCalls, cancelled };
console.log(JSON.stringify(out));
"""


def run_panel(ans, steps, nomic=False):
    import os
    env = dict(os.environ, STEPS=json.dumps(steps), **({"NOMIC": "1"} if nomic else {}))
    r = subprocess.run([NODE, "-e", HARNESS], input=vl.panel_html(ans), capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


ANS = vl.answers(SECTIONS, "Good evening, Seth. Here is your brief.")


@needs_node
def test_asking_for_the_briefing_reads_the_whole_brief_aloud():
    out = run_panel(ANS, [{"say": "what is today's briefing"}])
    said = " ".join(out["what is today's briefing"])
    assert said.startswith("Good evening, Seth.") and "Coming up." in said and "plus 0.41 percent" in said
    assert out["state"]["heard"].startswith("Heard: “what is today")


@needs_node
def test_asking_for_one_part_reads_only_that_part():
    out = run_panel(ANS, [{"say": "what drove it"}, {"say": "what is coming up"}])
    assert " ".join(out["what drove it"]) == ANS["drove"] and " ".join(out["what is coming up"]) == ANS["coming"]


@needs_node
def test_a_part_with_nothing_says_so_and_unknown_speech_offers_help():
    out = run_panel(ANS, [{"say": "any new filings"}, {"say": "tell me a joke"}])
    assert out["any new filings"] == ["There is nothing in that part of the brief today."]
    assert "I can read the whole brief" in out["tell me a joke"][0]


@needs_node
def test_read_button_works_without_a_microphone_and_long_text_is_split():
    long_text = " ".join(f"Sentence number {i} is here." for i in range(40))
    out = run_panel({"all": long_text}, [{"click": "read"}], nomic=True)
    parts = out["read"]
    assert len(parts) > 3 and all(len(p) <= 200 for p in parts) and " ".join(p.strip() for p in parts) == long_text


@needs_node
def test_status_says_done_only_after_the_last_sentence_finishes():
    text = " ".join(f"Sentence number {i} is here." for i in range(40))
    out = run_panel({"all": text}, [{"click": "read"}, {"finish": True}], nomic=True)
    f = out["finish"]
    assert f["before"] == "Reading\u2026" and f["stopBefore"] is False
    assert f["after"].startswith("Done") and f["stopAfter"] is True


@needs_node
def test_no_microphone_support_gives_a_clear_message_instead_of_failing():
    out = run_panel(ANS, [], nomic=True)
    assert "Read my brief" not in out["state"]["msg"]          # nothing was clicked yet
    import os
    r = subprocess.run([NODE, "-e", HARNESS.replace("const out = {};", "const out = {}; els.mic.onclick(); out.nomic = els.msg.textContent;")],
                       input=vl.panel_html(ANS), capture_output=True, text=True, env=dict(os.environ, STEPS="[]", NOMIC="1"))
    assert "cannot listen" in json.loads(r.stdout)["nomic"]


@needs_node
def test_microphone_errors_each_get_a_plain_message():
    out = run_panel(ANS, [{"error": "not-allowed"}, {"error": "no-speech"}, {"error": "network"}, {"error": "weird"}])
    assert "blocked" in out["err:not-allowed"] and "did not hear" in out["err:no-speech"]
    assert "internet" in out["err:network"] and "weird" in out["err:weird"]


@needs_node
def test_stop_phrase_silences_and_empty_brief_disables_the_buttons():
    out = run_panel(ANS, [{"say": "stop"}])
    assert out["stop"] == [] and out["state"]["msg"] == "Stopped." and out["state"]["cancelled"] >= 2
    empty = run_panel({}, [])
    assert empty["state"]["readDisabled"] and empty["state"]["micDisabled"] and "no brief" in empty["state"]["msg"]


# ---------------------------------------------------------------- on the real page
def page(monkeypatch, unlocked=True):
    import test_personalized_pages_smoke as sp
    return sp.run(monkeypatch, "pages/1_Daily_Brief.py", unlocked=unlocked)


def test_brief_page_shows_the_panel_with_the_same_text_as_the_written_brief(monkeypatch):
    st, _, _ = page(monkeypatch)
    (call,) = st.components.v1.html.call_args_list
    html = call.args[0]
    assert call.kwargs["height"] >= 140 and "Tap and ask" in html and "Here is your brief." in html
    assert "$" not in re.search(r"var ANSWERS = (.*?);\nvar INTENTS", html, re.S).group(1)       # percent only, like the page


def test_a_broken_voice_panel_never_breaks_the_brief(monkeypatch):
    import test_personalized_pages_smoke as sp
    st = MagicMock()
    st.components.v1.html.side_effect = RuntimeError("no components")
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    try:
        vl.render(SECTIONS, "Hi.")
    finally:
        sys.modules["streamlit"] = saved
    assert "Voice isn't available" in str(st.caption.call_args)


def test_nothing_is_shown_when_there_is_no_brief():
    st = MagicMock()
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    try:
        vl.render([], "Hi.")
    finally:
        sys.modules["streamlit"] = saved
    assert not st.components.v1.html.called


# ---------------------------------------------------------------- the home page shortcut
def test_ready_mode_makes_the_mic_pulse_and_take_focus_and_default_does_not():
    on, off = vl.panel_html({"all": "x"}, "dark", ready=True), vl.panel_html({"all": "x"}, "dark")
    assert 'class="primary ready"' in on and 'class="primary"' in off
    assert "Ready. Tap the mic" in on and "Ready." not in off
    assert "if (true) { try { micBtn.focus()" in on and "if (false) { try { micBtn.focus()" in off
    assert "prefers-reduced-motion" in on and "button.ready{animation:none}" in on
    for h in (on, off):
        assert not re.search(r"__[A-Z]+__", h.replace("__ANSWERS__", ""))


@needs_node
def test_ready_mode_puts_the_keyboard_on_the_mic_button():
    import os
    for ready, expect in ((True, "mic"), (False, None)):
        r = subprocess.run([NODE, "-e", HARNESS], input=vl.panel_html(ANS, "dark", ready), capture_output=True, text=True,
                           env=dict(os.environ, STEPS="[]"))
        assert json.loads(r.stdout)["state"]["focused"] == expect


def run_ui(clicked, switch_error=None):
    import ui
    st = MagicMock()
    st.session_state = {}
    st.button.return_value = clicked
    if switch_error:
        st.switch_page.side_effect = switch_error
    saved = sys.modules.get("streamlit")
    sys.modules["streamlit"] = st
    try:
        ui.voice_shortcut()
    finally:
        sys.modules["streamlit"] = saved
    return st


def test_shortcut_does_nothing_until_clicked():
    st = run_ui(False)
    assert st.button.call_args.args[0] == "\U0001f399\ufe0f Ask for today's briefing"
    assert st.session_state == {} and not st.switch_page.called


def test_shortcut_opens_the_daily_brief_ready_to_listen():
    st = run_ui(True)
    st.switch_page.assert_called_once_with("pages/1_Daily_Brief.py")
    assert st.session_state == {"voice_ready": True}
    assert (ROOT / "pages/1_Daily_Brief.py").exists() and 'st.Page("pages/1_Daily_Brief.py"' in (ROOT / "app.py").read_text()


def test_shortcut_falls_back_to_a_note_if_the_page_switch_fails():
    st = run_ui(True, RuntimeError("not registered"))
    assert "Daily Brief tab" in str(st.info.call_args)


def test_home_page_shows_the_shortcut(monkeypatch):
    import test_personalized_pages_smoke as sp
    st, _, snap = sp.run(monkeypatch, "dashboard.py", unlocked=False)
    labels = [c.args[0] for c in st.button.call_args_list if c.args]
    assert "\U0001f399\ufe0f Ask for today's briefing" in labels and snap == []


def with_flag(monkeypatch, flag):
    import test_personalized_pages_smoke as sp
    orig = getattr(sp.make_streamlit, "orig", sp.make_streamlit)         # never wrap an earlier wrapper

    def make(unlocked, extras=""):
        st = orig(unlocked, extras)
        if flag:
            st.session_state["voice_ready"] = True
        return st

    make.orig = orig
    monkeypatch.setattr(sp, "make_streamlit", make)
    return sp.run(monkeypatch, "pages/1_Daily_Brief.py", unlocked=True)


def test_brief_page_arrives_ready_only_once_after_the_shortcut(monkeypatch):
    st, _, _ = with_flag(monkeypatch, True)
    assert 'class="primary ready"' in st.components.v1.html.call_args.args[0]
    assert "voice_ready" not in st.session_state                      # used up, so later reruns are quiet
    st2, _, _ = with_flag(monkeypatch, False)
    assert 'class="primary ready"' not in st2.components.v1.html.call_args.args[0]
