"""PageContext glue, run end to end through assistant_lib.ask against the real libraries (only the network is faked)."""
import numpy as np
import pandas as pd

import assistant_lib as al
import assistant_ctx as ac
import holdings_lib as hl

RAW = pd.DataFrame({
    "Symbol": ["SCHD", "NVDA", "AAPL", "VOO", "SCHD"],
    "Description": ["SCHWAB US DIVIDEND EQUITY ETF", "NVIDIA CORP", "APPLE INC", "VANGUARD S&P 500 ETF", "SCHWAB US DIVIDEND EQUITY ETF"],
    "Class": ["ETF", "Stock", "Stock", "ETF", "ETF"],
    "Units": [60.0, 12.5, 30.0, 8.0, 40.0],
    "Market value": [2400.0, 2500.0, 2000.0, 1000.0, 1600.0],
    "Cost basis": [2100.0, 1400.0, 1600.0, 900.0, 1400.0],
    "Gain": [300.0, 1100.0, 400.0, 100.0, 200.0],
    "Weight %": [24.0, 25.0, 20.0, 10.0, 16.0],
})
MERGED = hl.by_symbol(RAW)
PORTFOLIO = {"raw": [], "pf": {}, "df": RAW, "holdings_df": RAW, "merged": MERGED}
QUOTES = {"SCHD": {"c": 28.0, "dp": -0.5}, "NVDA": {"c": 200.0, "dp": 2.0}, "AAPL": {"c": 190.0, "dp": -1.0}, "VOO": {"c": 500.0, "dp": 0.3},
          "SPY": {"c": 600.0, "dp": 0.2}}


def closes(start, drift, n=300):
    rng = np.random.default_rng(1)
    return pd.Series(start * np.cumprod(1 + drift + rng.normal(0, 0.004, n)), index=pd.bdate_range(end="2026-11-27", periods=n))


def core():
    return {"^GSPC": {"close": closes(5000, 0.0004), "error": None}, "^IXIC": {"close": closes(16000, 0.0006), "error": None},
            "^DJI": {"close": closes(38000, 0.0002), "error": None}, "^RUT": {"close": closes(2000, 0.0001), "error": None},
            "^VIX": {"close": closes(17, 0.0), "error": None}, "^TNX": {"close": closes(43, 0.0), "error": None}}


def hist(symbol):
    if symbol in ("SCHD", "AAPL", "VOO"):
        idx = [d for d in pd.date_range("2024-02-15", periods=12, freq="3MS") if d < pd.Timestamp("2026-11-29")]
        return {"divs": pd.Series({"SCHD": 0.65, "AAPL": 0.25, "VOO": 1.7}[symbol], index=idx), "error": None}
    return {"divs": pd.Series(dtype=float), "error": "no history"}


def make(unlocked=True, **over):
    kw = dict(portfolio=PORTFOLIO if unlocked else None, unlocked=unlocked, quotes=QUOTES, watch=[], fetch_quote=lambda s: {"c": 10.0, "dp": 1.0},
              load_core=core, load_history=hist, weights={"SCHD": 40.0, "NVDA": 25.0, "AAPL": 20.0, "VOO": 10.0}, today="2026-11-29")
    kw.update(over)
    return ac.PageContext(**kw)


def ask(text, **kw):
    return al.ask(text, make(**kw))


def test_driver_end_to_end():
    t = ask("what's the biggest driver in my portfolio").text
    assert "NVDA" in t and "percentage points" in t and "$" not in t


def test_shares_merge_accounts():
    assert "100 shares of SCHD" in ask("how many shares of SCHD do I own").text


def test_today_vs_benchmark():
    t = ask("how am I doing today").text
    assert "versus the S&P 500 up 0.20%" in t and "$" not in t


def test_market_from_closes_while_locked():
    t = ask("how's the market", unlocked=False).text
    assert "S&P 500" in t and "VIX" in t and "10-year yield" in t
    assert "unlock" in ask("what's my biggest holding", unlocked=False).text.lower()


def test_dividends_end_to_end():
    t = ask("what are my expected dividends").text
    assert "yields about" in t and "$" not in t
    assert "SCHD pays quarterly" in ask("does SCHD pay a dividend").text


def test_brief_end_to_end_has_no_markdown_or_dollars():
    t = ask("what's today's briefing").text
    assert "**" not in t and "$" not in t and len(t) > 40


def test_unlisted_symbol_quote_is_fetched_once():
    calls = []
    ctx = make(fetch_quote=lambda s: calls.append(s) or {"c": 50.0, "dp": 3.0})
    for _ in range(3):
        al.ask("how is TSM doing", ctx)
    assert calls == ["TSM"]


def test_failed_loads_become_polite_not_errors():
    def boom(*a):
        raise RuntimeError("yahoo down")
    assert "couldn't load" in ask("how's the market", load_core=boom).text
    assert "couldn't load" in ask("when do I get paid", load_history=boom).text
    assert "could not get a price" in ask("how is TSM doing", fetch_quote=boom).text


def test_locked_context_exposes_nothing_personal():
    c = make(unlocked=False)
    assert c.merged() is None and c.contributions() is None and c.day_move() is None and c.dividends() is None and c.brief() is None


def test_unlocked_without_a_portfolio_is_locked():
    c = make(portfolio=None)                     # "unlocked" flag set but nothing loaded
    assert c.unlocked is False and c.merged() is None and "unlock" in al.ask("what's my biggest holding", c).text.lower()


def test_dividend_histories_are_capped_at_twenty():
    many = pd.DataFrame({"Symbol": [f"T{i}" for i in range(30)], "Description": [f"CO {i}" for i in range(30)], "Class": "Stock", "Units": 1.0,
                         "Market value": 100.0, "Cost basis": 90.0, "Gain": 10.0, "Weight %": 1.0})
    asked = []
    c = make(portfolio={"raw": [], "pf": {}, "df": many, "holdings_df": many, "merged": hl.by_symbol(many)},
             load_history=lambda s: asked.append(s) or {"divs": pd.Series(dtype=float), "error": "no history"})
    c.dividends()
    assert len(asked) == ac.MAX_HISTORIES == 20


def test_one_failed_index_does_not_break_the_rest():
    bad = core()
    bad["^VIX"] = {"close": pd.Series(dtype=float), "error": "no data"}
    c = make(load_core=lambda: bad)
    assert c.market()["vix"] is None and "S&P 500" in c.market()["idx"]
    assert "S&P 500" in al.ask("how's the market", c).text and "couldn't load" in al.ask("what's the vix", c).text
