"""The question-understanding layer and the answers behind 'ask your dashboard'."""
import pandas as pd
import pytest

import assistant_lib as al

MERGED = pd.DataFrame({
    "Symbol": ["SCHD", "NVDA", "AAPL", "VOO", "PLTR"],
    "Description": ["SCHWAB US DIVIDEND EQUITY ETF", "NVIDIA CORP", "APPLE INC", "VANGUARD S&P 500 ETF", "PALANTIR TECHNOLOGIES"],
    "Class": ["ETF", "Stock", "Stock", "ETF", "Stock"],
    "Units": [100.0, 12.5, 30.0, 8.0, 1.0],
    "Market value": [4000.0, 2500.0, 2000.0, 1000.0, 500.0],
    "Cost basis": [3500.0, 1400.0, 1600.0, 900.0, 520.0],
    "Weight %": [40.0, 25.0, 20.0, 10.0, 5.0],
    "Gain %": [12.0, 80.0, 25.0, 9.0, -4.0],
})
KNOWN = al.known_symbols(MERGED)

PHRASES = [
    ("what's the biggest driver in my portfolio", "driver", None),
    ("whats moving my portfolio today", "driver", None),
    ("why am I down today", "driver", "neg"),
    ("what's dragging me down", "driver", "neg"),
    ("what's helping my portfolio", "driver", "pos"),
    ("how many shares of NVDA do I own", "shares", None),
    ("how many shares of nvidia do i have", "shares", None),
    ("do I own Apple", "shares", None),
    ("how much of my portfolio is SCHD", "weight", None),
    ("how's the market", "market", None),
    ("how is the s&p doing", "market", None),
    ("what's the vix", "market", None),
    ("what's the 10 year yield", "market", None),
    ("how's the nasdaq this month", "market", None),
    ("what are my expected dividends", "dividends", None),
    ("when do I get paid next", "dividends", None),
    ("does SCHD pay dividends", "dividends", None),
    ("what's my dividend yield", "dividends", None),
    ("what's today's briefing", "brief", None),
    ("give me my brief", "brief", None),
    ("what's my biggest holding", "top", None),
    ("top three positions", "top", None),
    ("best performers", "gain", "pos"),
    ("worst performer", "gain", "neg"),
    ("how am I doing today", "today", None),
    ("how's PLTR doing", "status", None),
    ("how is apple doing today", "status", None),
    ("n v d a", "status", None),
    ("how many positions do I have", "count", None),
    ("am I diversified", "spread", None),
    ("what can you do", "help", None),
    ("banana", "unknown", None),
]


@pytest.mark.parametrize("text,intent,polarity", PHRASES)
def test_phrases(text, intent, polarity):
    q = al.parse(text, KNOWN)
    assert q.intent == intent
    if polarity:
        assert q.polarity == polarity


def test_symbols_by_name_spelling_and_capitals():
    assert al.parse("shares of nvidia", KNOWN).symbols == ["NVDA"]
    assert al.parse("how many shares of n v d a", KNOWN).symbols == ["NVDA"]
    assert al.parse("how is TSM doing", KNOWN).symbols == ["TSM"]            # typed capitals, not held
    assert al.parse("how am I doing", KNOWN).symbols == []                  # 'I' and 'AM' are not tickers
    assert al.parse("what is the market doing", KNOWN).symbols == []


def test_top_n_period_and_index():
    assert al.parse("top five holdings", KNOWN).n == 5
    assert al.parse("how's the market this year", KNOWN).period == "YTD"
    assert al.parse("how is the dow today", KNOWN).market_name == "Dow"
    assert al.parse("s and p 500 this week", KNOWN).market_name == "S&P 500"


def test_description_first_word_names_a_holding():
    assert al.parse("how many shares of palantir", KNOWN).symbols == ["PLTR"]
    assert al.parse("how many shares of schwab", KNOWN).symbols == ["SCHD"]


# ---------------------------------------------------------------- answers
class Ctx:
    def __init__(self, unlocked=True, **kw):
        self.unlocked = unlocked
        self.watch = []
        self.kw = kw

    def merged(self):
        return MERGED if self.unlocked else None

    def quote(self, sym):
        return self.kw.get("quotes", {}).get(sym)

    def contributions(self):
        return self.kw.get("contrib", pd.DataFrame({
            "Symbol": ["NVDA", "SCHD", "AAPL", "VOO"], "Share %": [25.0, 40.0, 20.0, 10.0], "Move %": [2.0, -0.5, -1.0, 0.3],
            "Contribution pp": [0.50, -0.20, -0.20, 0.03]}))

    def day_move(self):
        return self.kw.get("move", {"pct": 0.4, "coverage": 1.0})

    def benchmark(self):
        return self.kw.get("bench", 0.2)

    def market(self):
        return self.kw.get("market", {
            "idx": {"S&P 500": {"1D": 0.004, "1M": 0.02}, "Nasdaq": {"1D": 0.008, "1M": 0.03}, "Dow": {"1D": -0.001, "1M": 0.01}},
            "latest": None, "sp": {"vs200": 0.04, "trend": "up"}, "vix": 17.2, "ten": {"level": 4.3, "m1": 0.1}})

    def dividends(self):
        return self.kw.get("divs")

    def brief(self):
        return self.kw.get("brief")


def ask(text, **kw):
    return al.ask(text, Ctx(**kw))


def test_locked_personal_questions_ask_for_unlock():
    for t in ("how many shares of NVDA", "what's my biggest holding", "what's the biggest driver", "when do I get paid"):
        assert "unlock" in ask(t, unlocked=False).text.lower()


def test_market_works_while_locked():
    r = ask("how's the s&p doing", unlocked=False)
    assert "S&P 500" in r.text and "up 0.4%" in r.text


def test_shares_answer_is_a_count_and_never_dollars():
    r = ask("how many shares of nvidia do I own")
    assert "12.5 shares of NVDA" in r.text and "$" not in r.text
    assert "do not hold" in ask("how many shares of TSM").text


def test_driver_polarity_and_wording():
    t = ask("what's the biggest driver in my portfolio").text
    assert "NVDA" in t and "+0.50" in t and "$" not in t
    t = ask("what's dragging me down").text
    assert "biggest drag is SCHD" in t
    assert "nothing is dragging" in ask("what's dragging me", contrib=pd.DataFrame({"Symbol": ["A"], "Share %": [10.0], "Move %": [1.0], "Contribution pp": [0.1]})).text.lower()


def test_other_timeframes_for_holdings_are_called_out():
    assert "only see today" in ask("biggest driver this month").text.lower()


def test_top_and_weight_use_percent():
    t = ask("what's my biggest holding").text
    assert "SCHD" in t and "%" in t and "$" not in t
    assert "SCHD is" in ask("how much of my portfolio is SCHD").text
    t = ask("top two positions").text
    assert t.startswith("Your biggest 2 positions are SCHD at") and "NVDA" in t


def test_gain_best_and_worst():
    assert "NVDA" in ask("best performers").text
    assert "PLTR" in ask("worst performer").text
    assert "since you bought" in ask("am I up on NVDA").text


def test_status_uses_public_price_and_weight():
    t = ask("how is apple doing", quotes={"AAPL": {"c": 190.0, "dp": -1.2}}).text
    assert "AAPL is trading at 190.00" in t and "down 1.2%" in t and "% of your invested" in t
    assert "could not get a price" in ask("how is apple doing").text


def test_market_variants():
    assert "VIX" in ask("what's the vix").text
    assert "4.30%" in ask("10 year yield").text
    assert "Nasdaq" in ask("how's the nasdaq today").text
    assert "month" in ask("how's the market this month").text


def test_spread_and_count():
    assert "5 different positions" in ask("how many positions do I have").text
    assert "largest" in ask("am I diversified").text


def test_unknown_and_help_have_examples():
    assert "Try:" in ask("banana").text
    assert "Try:" in ask("what can you do").text


def test_failures_never_raise():
    class Boom(Ctx):
        def contributions(self):
            raise RuntimeError("x")
    r = al.answer(al.parse("biggest driver", KNOWN), Boom())
    assert "couldn't load" in r.text


def test_spoken_spells_tickers_and_drops_symbols():
    r = ask("how many shares of nvidia")
    assert "N V D A" in r.spoken and "NVDA" not in r.spoken
    assert "percent" in ask("how much of my portfolio is SCHD").spoken


# ---------------------------------------------------------------- dividends and brief, built with the real library
def _divs():
    import dividend_lib as dl
    today = pd.Timestamp("2026-11-29")
    def quarterly(amount, start_month):
        idx = [pd.Timestamp(2024, 1, 1) + pd.DateOffset(months=start_month + 3 * i) for i in range(12)]
        return pd.Series(amount, index=[d for d in idx if d < today])
    hist = {"SCHD": quarterly(0.65, 2), "AAPL": quarterly(0.25, 1), "VOO": quarterly(1.7, 2)}
    profiles = {s: dl.dividend_profile(h, today) for s, h in hist.items()}
    table = dl.company_table(MERGED, pd.Series({"SCHD": 100.0, "AAPL": 20.0, "VOO": 40.0}), profiles)
    port = dl.portfolio_income(table)
    proj = dl.project_payments({"SCHD": 100.0, "AAPL": 30.0, "VOO": 8.0}, profiles, today, 12, {})
    return {"table": table, "port": port, "proj": proj}


def test_dividend_overview_and_next_payments_use_percent_and_dates():
    d = _divs()
    t = ask("what are my expected dividends", divs=d).text
    assert "yields about" in t and "estimates" in t and "$" not in t
    t = ask("when do I get paid next", divs=d).text
    assert t.startswith("Your next payments are expected from") and "$" not in t


def test_dividend_for_one_symbol():
    d = _divs()
    assert "SCHD pays quarterly" in ask("does SCHD pay dividends", divs=d).text
    assert "does not currently pay" in ask("does nvidia pay a dividend", divs=d).text
    assert "do not hold" in ask("does TSM pay dividends", divs=d).text


def test_dividends_unavailable_is_polite():
    assert "couldn't load" in ask("what are my dividends").text


def test_brief_answer_picks_headline_sections():
    secs = [("Bottom line", ["You are up 0.4% today.", "The S&P 500 is up 0.2%."]), ("What drove it", ["NVDA led."]),
            ("Coming up", ["AAPL reports Thursday."]), ("Filings", ["ignore me"])]
    t = ask("what's today's briefing", brief=secs).text
    assert "You are up" in t and "NVDA led" in t and "AAPL reports" in t and "ignore me" not in t
    assert "Unlock" in ask("what's today's briefing", unlocked=False).text


def test_market_overview_is_plain_text_without_markdown_or_dates():
    t = ask("how's the market").text
    assert "S&P 500" in t and "Nasdaq" in t and "down 0.1%" in t
    assert "4.0% above its 200-day average" in t and "uptrend" in t and "VIX is 17.2" in t and "4.30%" in t
    assert "**" not in t


# ---------------------------------------------------------------- guards found by mutation checks
def test_a_gain_question_about_a_holding_is_not_a_shares_question():
    assert al.parse("do I have a gain on NVDA", KNOWN).intent == "gain"
    assert al.parse("how many shares of NVDA do I have", KNOWN).intent == "shares"


def _names(rows):
    return al.known_symbols(pd.DataFrame(rows, columns=["Symbol", "Description"]))


def test_short_or_shared_first_words_never_become_ticker_names():
    k = _names([("TTD", "THE TRADE DESK INC"), ("VOO", "VANGUARD S&P 500 ETF"), ("VTI", "VANGUARD TOTAL MARKET ETF"), ("ARKK", "ARK INNOVATION ETF")])
    assert al.parse("how is the market doing", k).symbols == []                 # "the" is not The Trade Desk
    assert al.parse("how many shares of vanguard", k).symbols == []             # two Vanguard funds: ambiguous, so no guess
    assert "ark" not in k and k.get("innovation") == "ARKK"                       # skips the three-letter word, uses the next one
    assert al.parse("how many shares of voo", k).symbols == ["VOO"]


def test_smallest_position_and_least_are_top_questions_in_reverse():
    q = al.parse("what's my smallest position", KNOWN)
    assert q.intent == "top" and q.polarity == "neg"
    t = ask("what's my smallest position").text
    assert t.startswith("Your smallest position is PLTR at")


# ---------------------------------------------------------------- exact wording of the answers people hear most
def test_today_answer_wording():
    assert ask("how am I doing today").text == (
        "Your portfolio is up 0.40% today, versus the S&P 500 up 0.20%. "
        "The biggest driver is NVDA, up 2.0% and worth +0.50 percentage points to your day.")
    down = ask("how am I doing today", move={"pct": -1.234, "coverage": 0.8}, bench=None).text
    assert down == ("Your portfolio is down 1.23% today. The biggest driver is SCHD, down 0.5% and worth -0.20 percentage points to your day. "
                    "That covers 80% of your invested money; the rest had no live price.")


def test_driver_answer_wording_and_direction_of_the_day():
    assert ask("what's the biggest driver in my portfolio").text == (
        "Today's biggest driver is NVDA, which is up 2.0% and is 25% of your priced holdings, so it moved your portfolio by +0.50 percentage points. "
        "Next: VOO at +0.03 points. Overall you are up 0.40% today.")
    t = ask("what's the biggest driver in my portfolio", move={"pct": -0.9, "coverage": 1.0}).text
    assert t.startswith("Today's biggest driver is SCHD, which is down 0.5%") and "Next: AAPL at -0.20 points." in t and t.endswith("Overall you are down 0.90% today.")
    assert ask("what's dragging me down").text == (
        "Today's biggest drag is SCHD, which is down 0.5% and is 40% of your priced holdings, so it moved your portfolio by -0.20 percentage points. "
        "Next: AAPL at -0.20 points.")


def test_spoken_driver_answer_reads_naturally():
    sp = ask("what's dragging me down").spoken
    assert "S C H D" in sp and "minus 0.20 percentage points" in sp and "(" not in sp and "%" not in sp


def test_no_answer_ever_contains_a_dollar_sign_for_any_question():
    d = _divs()
    secs = [("Bottom line", ["You are up 0.4% today."]), ("Coming up", ["AAPL reports Thursday."])]
    for text, _, _ in PHRASES:
        for locked in (False, True):
            r = ask(text, unlocked=not locked, divs=d, brief=secs, quotes={"AAPL": {"c": 190.0, "dp": 1.0}, "NVDA": {"c": 200.0, "dp": 2.0}})
            assert "$" not in r.text and "$" not in r.spoken, (text, r.text)


def test_next_payments_group_tickers_that_pay_the_same_day():
    d = _divs()
    t = ask("when do I get paid next", divs=d).text
    assert t.count("around") <= 2 and "SCHD" in t and t.startswith("Your next payments are expected from ")
    first_day = d["proj"].iloc[0]["PayDate"]
    same = list(dict.fromkeys(d["proj"][d["proj"]["PayDate"] == first_day]["Symbol"]))
    assert al.join(same) + f" around {first_day:%B} {first_day.day}" in t


def test_spread_answer_wording():
    t = ask("am I diversified").text
    assert t.startswith("You hold 5 positions. The largest is SCHD at 40%.") and "top five" not in t
    assert "By type: " in t and "50% ETF" in t and "50% stock" in t
    many = MERGED.copy()
    many = pd.concat([many, pd.DataFrame({"Symbol": ["X1", "X2"], "Description": ["X", "Y"], "Class": ["Stock", "Stock"], "Units": [1.0, 1.0],
                                         "Market value": [100.0, 100.0], "Cost basis": [90.0, 90.0], "Weight %": [1.0, 1.0], "Gain %": [1.0, 1.0]})], ignore_index=True)
    class C(Ctx):
        def merged(self): return many
    assert "the top five make up" in al.ask("am I diversified", C()).text


def test_payment_groups_list_two_dates_and_never_repeat_a_ticker():
    d = _divs()
    d["proj"] = pd.DataFrame({
        "Symbol": ["SCHD", "AAPL", "SCHD", "VOO", "SCHD"],
        "PayDate": pd.to_datetime(["2026-12-15", "2026-12-15", "2026-12-15", "2027-03-03", "2027-06-20"]),
        "Amount": [1.0, 1.0, 1.0, 1.0, 1.0]})
    t = ask("when do I get paid next", divs=d).text
    assert t.startswith("Your next payments are expected from SCHD and AAPL around December 15, then VOO around March 3.")
    assert "June" not in t                                  # only the next two pay dates
