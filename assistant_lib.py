"""
The brain behind "ask your dashboard". It turns a spoken or typed question into a plain-English answer, using only
rules and the numbers the app already has. No AI, no paid service, no network of its own.

  parse(text, known)   -> Query   (what is being asked, about which tickers, how far back)
  answer(query, ctx)   -> Reply   (the words to show and the words to say out loud)

`ctx` is anything with the small set of methods listed in Context below; the page supplies one built on its cached
data, and the tests supply a fake. Nothing here imports Streamlit.

House rules, same as the rest of the app: holdings are described in percent, never in dollars (share counts are the
one quantity you can ask for). Public prices are fine. Past performance only; never a buy or sell suggestion.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import pandas as pd

import holdings_lib as hl
import market_lib as ml
import voice_lib as vl

# ---------------------------------------------------------------- what we understand
ALIASES = {
    "apple": "AAPL", "microsoft": "MSFT", "nvidia": "NVDA", "amazon": "AMZN", "google": "GOOGL", "alphabet": "GOOGL",
    "meta": "META", "facebook": "META", "tesla": "TSLA", "netflix": "NFLX", "costco": "COST", "walmart": "WMT",
    "disney": "DIS", "coke": "KO", "jpmorgan": "JPM", "visa": "V", "intel": "INTC", "palantir": "PLTR", "pepsi": "PEP",
    "chevron": "CVX", "exxon": "XOM", "broadcom": "AVGO", "oracle": "ORCL", "salesforce": "CRM", "adobe": "ADBE",
    "mastercard": "MA", "starbucks": "SBUX", "nike": "NKE", "boeing": "BA", "ford": "F", "uber": "UBER",
}
# Words that look like tickers when typed in capitals but are not.
NOT_TICKERS = {"A", "I", "AM", "IS", "IT", "IN", "ON", "OF", "TO", "MY", "ME", "DO", "THE", "AND", "FOR", "ARE", "ETF", "AT",
               "UP", "US", "ALL", "ANY", "CAN", "HOW", "WHAT", "WHY", "WHO", "WHEN", "NOT", "YOU", "HAS", "HAVE", "OWN", "BIG",
               "TOP", "NEW", "NOW", "ONE", "TWO", "SO", "OR", "IF", "AS", "BY", "NO", "OK", "YES", "PE", "SP", "VIX", "YTD", "USA"}
MARKET_NAMES = {"S&P 500": ("sandp", "sp500", "spx"), "Nasdaq": ("nasdaq",), "Dow": ("dow", "djia"), "Russell 2000": ("russell",)}
PERIODS = [("YTD", r"\b(year to date|ytd|this year)\b"), ("1Y", r"\b(past year|last year|12 months|twelve months|one year)\b"),
           ("3M", r"\b(3 months|three months|quarter|90 days)\b"), ("1M", r"\b(this month|past month|last month|30 days|a month)\b"),
           ("1W", r"\b(this week|past week|last week|7 days|a week)\b"), ("1D", r"\b(today|right now|this morning|so far)\b")]
PERIOD_WORDS = {"1D": "today", "1W": "over the past week", "1M": "over the past month", "3M": "over the past three months",
                "1Y": "over the past year", "YTD": "so far this year"}
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

# (intent, [(regex on the normalized question, weight)]). The highest total wins; ties go to the earlier row.
INTENTS: list[tuple[str, list[tuple[str, int]]]] = [
    ("help", [(r"\b(help|what can you do|what can i ask|what do you know|how do you work|what are you able)\b", 6)]),
    ("brief", [(r"\bbrief(ing|s)?\b", 6), (r"\bsummar(y|ize|ise)\b", 5), (r"\bcatch me up\b", 6), (r"\bwhat happened\b", 5),
               (r"\b(rundown|run down|overview)\b", 4), (r"\bupdate me\b", 5), (r"\bgive me the (news|update)\b", 5)]),
    ("today", [(r"\bhow (am|are|did|do) (i|we)\b.*\b(do|doing|did|today|going)\b", 6), (r"\b(am|are) (i|we) (up|down|green|red|ahead|behind)\b", 6),
               (r"\bhow is my (portfolio|account|money|day|stocks|investments)\b", 6), (r"\bmy (portfolio|account) (today|doing|did)\b", 5),
               (r"\bhow did my (portfolio|account|day|stocks)\b", 6), (r"\bhow much (am|have) i (up|down|made|lost)\b", 5)]),
    ("driver", [(r"\b(driver|drivers|driving|drove|drive)\b", 6), (r"\b(mover|movers|moved|moving)\b", 5), (r"\bcontribut\w*\b", 6),
                (r"\b(helping|helped|hurting|hurt|dragging|drag|lifting|pushing|pulling|weighing)\b", 5), (r"\bwhy (am i|is my|did my|are we)\b", 9),
                (r"\bwhat (is|was) (moving|behind|causing)\b", 6), (r"\bwho is (winning|losing)\b", 5), (r"\bbiggest (winner|loser|gainer)\b", 5)]),
    ("top", [(r"\b(biggest|largest|top|main|heaviest|bigger|larger|smallest|tiniest|lowest|least)\b.*\b(holding|holdings|position|positions|stock|stocks|bet|bets|investment|investments|fund|funds|names)\b", 6),
             (r"\bwhat do i own (the )?most\b", 6), (r"\bmost of my (money|portfolio)\b", 6), (r"\bwhere is (most|the most) of my\b", 6),
             (r"\bmy top\b", 5), (r"\blargest\b", 3)]),
    ("shares", [(r"\bhow many (shares|units|stocks of|shares of)\b", 7), (r"\bnumber of shares\b", 7), (r"\bshares (do )?i (own|have|hold)\b", 7),
                (r"\bdo i (own|have|hold)\b", 6), (r"\bam i (holding|invested in)\b", 6), (r"\bhow much (do )?i (own|hold|have)\b", 3)]),
    ("weight", [(r"\bhow much of my (portfolio|money|account)\b", 7), (r"\b(percent|percentage|weight|allocation|exposure)\b", 4),
                (r"\bhow much (do )?i (have|own|hold) (in|of)\b", 5), (r"\bwhat (share|part|portion) of my\b", 6)]),
    ("gain", [(r"\b(gain|gains|profit|profits|made|profitable|cost basis|since i (bought|purchased|got)|total return|my return)\b", 5),
              (r"\b(best|worst) (performer|performers|performing|investment|pick)\b", 7), (r"\bam i (up|down) on\b", 7),
              (r"\bhow much (have|did) i (made|make|lost|lose)\b", 6), (r"\bperforming\b", 3)]),
    ("dividends", [(r"\bdividend\w*\b", 7), (r"\b(payout|payouts|distribution|distributions)\b", 5), (r"\bpassive income\b", 6),
                   (r"\bwhen (do|will) (i|we) (get )?paid\b", 7), (r"\b(pays|paying|paid) me\b", 5), (r"\bincome\b", 4), (r"\bex dividend\b", 7)]),
    ("market", [(r"\b(market|markets|wall street|nasdaq|dow|russell|sandp|sp500|vix|volatility|treasury|treasuries)\b", 6),
                (r"\b(indexes|indices|index)\b", 4), (r"\b(10 year|ten year|yield curve|interest rates?|rates)\b", 4), (r"\bstocks (today|doing)\b", 3)]),
    ("spread", [(r"\b(diversif\w*|concentrat\w*|balanced|balance|asset mix|spread out|too much in|all my eggs)\b", 6), (r"\bhow risky\b", 3)]),
    ("count", [(r"\bhow many (positions|holdings|tickers|companies|different|stocks do i|funds do i|things do i)\b", 7)]),
    ("status", [(r"\b(doing|price|trading|quote|worth|cost|costs|going)\b", 2), (r"\b(how is|how are|hows|what is) (the )?\w+ (doing|at|trading)\b", 4)]),
]
PRIORITY = [name for name, _ in INTENTS]
PERSONAL = {"today", "driver", "top", "shares", "weight", "gain", "spread", "count"}

EXAMPLES = ["what's the biggest driver in my portfolio", "how many shares of NVDA do I own", "how's the market",
            "what are my expected dividends", "what's today's briefing"]


@dataclass
class Query:
    intent: str
    symbols: list[str] = field(default_factory=list)
    polarity: str | None = None          # "pos" (helping, best) or "neg" (hurting, worst)
    n: int | None = None                 # "top three"
    period: str | None = None            # 1D 1W 1M 3M 1Y YTD
    market_name: str | None = None       # which index, if one was named
    text: str = ""
    scores: dict = field(default_factory=dict)


@dataclass
class Reply:
    text: str
    spoken: str
    intent: str


class Context(Protocol):
    """What the page supplies. Every method may return None when the data is not available."""
    unlocked: bool
    def merged(self) -> pd.DataFrame | None: ...          # one row per ticker: Symbol, Description, Units, Class, Gain %
    def quote(self, symbol: str) -> dict | None: ...      # Finnhub-style: c (price), dp (day %)
    def contributions(self) -> pd.DataFrame | None: ...   # holdings_lib.contributions
    def day_move(self) -> dict | None: ...                # {"pct", "coverage"}
    def benchmark(self) -> float | None: ...              # S&P 500 day %, e.g. 0.22
    def market(self) -> dict | None: ...
    def dividends(self) -> dict | None: ...
    def brief(self) -> list | None: ...


# ---------------------------------------------------------------- reading the question
def norm(text: str) -> str:
    """Lowercase, contractions undone, speech-to-text quirks smoothed, punctuation gone."""
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"s\s*(&|and)\s*p(\s*500)?|s\s*p\s*500|sp\s*500", " sandp ", t)
    for a, b in (("what's", "what is"), ("whats", "what is"), ("how's", "how is"), ("hows", "how is"), ("where's", "where is"),
                 ("that's", "that is"), ("who's", "who is"), ("i'm", "i am"), ("im", "i am"), ("i've", "i have"), ("ive", "i have"),
                 ("don't", "do not"), ("today's", "today"), ("todays", "today"), ("it's", "it is"), ("there's", "there is")):
        t = re.sub(r"(?<![a-z'])" + re.escape(a) + r"(?![a-z'])", b, t)
    t = t.replace("%", " percent ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def known_symbols(merged: pd.DataFrame | None, extra: list[str] | None = None) -> dict[str, str]:
    """lowercase word -> ticker, from the tickers you hold, their names, the watchlist and a short list of famous names."""
    out = {a: s for a, s in ALIASES.items()}
    names: dict[str, set] = {}
    syms = list(extra or [])
    if merged is not None and not merged.empty:
        for sym, desc in zip(merged["Symbol"], merged.get("Description", [""] * len(merged))):
            syms.append(sym)
            for w in re.findall(r"[a-z]+", str(desc or "").lower()):
                if len(w) >= 4 and w not in {"corp", "corporation", "company", "inc", "class", "common", "stock", "shares", "fund", "trust", "index", "capital", "group", "holdings", "etf"}:
                    names.setdefault(w, set()).add(sym)
                    break          # first meaningful word of the name only
    for s in syms:
        if s and s != "?":
            out[str(s).lower().replace("-", "").replace(".", "")] = str(s).upper()
    for w, owners in names.items():
        if len(owners) == 1 and w not in out:
            out[w] = next(iter(owners))
    return out


def find_symbols(raw: str, known: dict[str, str]) -> list[str]:
    """Tickers named in the question: spoken names ("nvidia"), spelled letters ("n v d a"), or typed capitals ("PLTR")."""
    found: list[str] = []

    def add(s):
        if s and s not in found:
            found.append(s)

    tokens = norm(raw).split()
    i = 0
    while i < len(tokens):
        j = i
        while j < len(tokens) and len(tokens[j]) == 1:
            j += 1
        if j - i >= 2:                                                  # a run of single letters: "n v d a"
            run = tokens[i:j]
            for cand in (run, run[1:] if run[0] in "ai" else None, run[:-1] if run[-1] in "ai" else None):
                if cand and len(cand) >= 2 and "".join(cand) in known:
                    add(known["".join(cand)])
                    break
            i = j
            continue
        t = tokens[i]
        if t in known and not (len(t) == 1):
            add(known[t])
        elif len(t) == 1 and t in known and t not in "ai":              # a one-letter ticker like "v" or "f", only when it is not a word
            add(known[t])
        i += 1
    for w in re.findall(r"\b[A-Z]{2,5}\b", str(raw or "")):             # typed capitals that are not ordinary words
        if w not in NOT_TICKERS and w.lower() not in known:
            add(w)
    return found


def parse(text: str, known: dict[str, str] | None = None) -> Query:
    t = norm(text)
    known = known or {}
    scores: dict[str, int] = {}
    for name, pats in INTENTS:
        s = sum(w for p, w in pats if re.search(p, t))
        if s:
            scores[name] = s
    symbols = find_symbols(text, known)
    polarity = "neg" if re.search(r"\b(hurting|hurt|dragging|drag|worst|losing|loser|losers|down|weighing|pulling|lowest|bottom|smallest|least)\b", t) else \
        "pos" if re.search(r"\b(helping|helped|lifting|best|winning|winner|winners|pushing|highest|biggest gainer)\b", t) else None
    n = None
    m = re.search(r"\btop (\d+|" + "|".join(NUMBER_WORDS) + r")\b", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMBER_WORDS[m.group(1)]
    period = next((p for p, pat in PERIODS if re.search(pat, t)), None)
    mname = next((nm for nm, keys in MARKET_NAMES.items() if any(re.search(rf"\b{k}\b", t) for k in keys)), None)
    if re.search(r"\bvix|volatility\b", t):
        mname = "VIX"
    elif re.search(r"\b(10 year|ten year|treasury|treasuries|yield curve)\b", t) and not re.search(r"\bdividend", t):
        mname = "10-year"
    if "shares" in scores and "gain" in scores and not re.search(r"\bhow many\b", t):
        scores["shares"] -= 4
    if symbols and not scores:
        scores["status"] = 1
    if symbols and set(scores) <= {"status"}:
        scores["status"] = max(scores.get("status", 0), 4)             # "NVDA today", "how is Apple doing"
    if "status" in scores and not symbols and len(scores) > 1:
        scores.pop("status")
    if not symbols:
        scores.pop("status", None)
    if "market" in scores and symbols and scores["market"] < 7:
        scores["market"] -= 2
    intent = "unknown"
    if scores:
        top = max(scores.values())
        intent = next(n for n in PRIORITY if scores.get(n) == top)
    if intent == "unknown" and re.search(r"\b(portfolio|holdings|account|my stocks)\b", t):
        intent = "today"
    return Query(intent=intent, symbols=symbols, polarity=polarity, n=n, period=period, market_name=mname, text=str(text or "").strip(), scores=scores)


# ---------------------------------------------------------------- saying numbers
def pct(x: float | None, digits: int = 1, sign: bool = False) -> str:
    if x is None or pd.isna(x):
        return "n/a"
    return f"{x:+.{digits}f}%" if sign else f"{x:.{digits}f}%"


def move_words(x: float, digits: int = 1, unit: str = "%") -> str:
    """'up 0.4%', 'down 1.2%', 'flat'."""
    if abs(x) < 0.05 * 10 ** (1 - digits) / 1:
        return "flat"
    return f"{'up' if x > 0 else 'down'} {abs(x):.{digits}f}{unit}"


def join(items: list[str]) -> str:
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else (", ".join(items[:-1]) + " and " + items[-1]) if items else ""


def units_text(u: float) -> str:
    return f"{u:,.0f}" if abs(u - round(u)) < 1e-6 else f"{u:,.3f}".rstrip("0").rstrip(".")


def name_of(merged: pd.DataFrame | None, sym: str) -> str:
    if merged is not None and not merged.empty:
        row = merged[merged["Symbol"] == sym]
        if not row.empty:
            d = str(row.iloc[0].get("Description") or "").strip()
            if d:
                return d.title() if d.isupper() else d
    return sym


# ---------------------------------------------------------------- the answers
LOCKED = "I need your account unlocked to answer that. Unlock it in the sidebar, then ask me again."
NO_DATA = "I couldn't load that right now. Give it a minute and ask again."


def _spoken(text: str, merged: pd.DataFrame | None, extra: list[str]) -> str:
    """The same words, with tickers spelled out letter by letter so the voice does not mangle them."""
    syms = {str(s) for s in (merged["Symbol"] if merged is not None and not merged.empty else []) if s and s != "?"}
    syms |= {s for s in extra if s}
    out = text
    for s in sorted(syms, key=len, reverse=True):
        if 2 <= len(s) <= 5 and s.isalpha() and s.isupper():
            out = re.sub(rf"\b{s}\b", " ".join(s), out)
    return vl.speakable(out)


def _held_row(merged: pd.DataFrame | None, sym: str):
    if merged is None or merged.empty:
        return None
    row = merged[merged["Symbol"] == sym]
    return None if row.empty else row.iloc[0]


def a_help(q, ctx):
    return ("I can talk about your portfolio, the market and your dividends. Try: " + "; ".join(f"“{e}”" for e in EXAMPLES[:4]) + ".")


def a_brief(q, ctx):
    if not ctx.unlocked:
        m = a_market(Query("market", text=q.text), ctx)
        return m + " Unlock your account in the sidebar and I can brief you on your own holdings too."
    secs = ctx.brief()
    if not secs:
        return NO_DATA
    want = ("Bottom line", "What drove it", "Coming up")
    lines: list[str] = []
    for title, bullets in secs:
        if title in want and bullets:
            lines += [b.replace("**", "").replace("`", "") for b in bullets[:2 if title != "Bottom line" else 3]]
    return " ".join(lines) if lines else NO_DATA


def _toward(c: pd.DataFrame, pol: str | None) -> pd.DataFrame:
    """Movers ranked by how much they moved your portfolio. pol "pos" keeps the gainers, "neg" the decliners; None keeps all by size.
    If nothing went that way, falls back to all of them so there is always something to say."""
    if pol == "pos":
        rows = c[c["Contribution pp"] > 0].sort_values("Contribution pp", ascending=False, kind="stable")
    elif pol == "neg":
        rows = c[c["Contribution pp"] < 0].sort_values("Contribution pp", kind="stable")
    else:
        rows = c
    return rows if not rows.empty else c


def _day_direction(mv: dict | None) -> str | None:
    if not mv or mv.get("pct") is None or abs(mv["pct"]) < 0.005:
        return None
    return "neg" if mv["pct"] < 0 else "pos"


def a_today(q, ctx):
    mv = ctx.day_move()
    if not mv or mv.get("pct") is None:
        return NO_DATA
    bench = ctx.benchmark()
    out = f"Your portfolio is {move_words(mv['pct'], 2)} today"
    if bench is not None:
        out += f", versus the S&P 500 {move_words(bench, 2)}"
    out += "."
    c = ctx.contributions()
    if c is not None and not c.empty:
        top = _toward(c, _day_direction(mv)).iloc[0]
        out += f" The biggest driver is {top['Symbol']}, {move_words(top['Move %'], 1)} and worth {top['Contribution pp']:+.2f} percentage points to your day."
    if mv.get("coverage", 1) < 0.9:
        out += f" That covers {mv['coverage'] * 100:.0f}% of your invested money; the rest had no live price."
    return out


def a_driver(q, ctx):
    c = ctx.contributions()
    if c is None or c.empty:
        return NO_DATA
    mv = ctx.day_move()
    lead = "" if q.period in (None, "1D") else f"I can only see today's moves on your holdings, not {PERIOD_WORDS[q.period]}, so here is today. "
    if q.polarity == "neg":
        rows, kind = c[c["Contribution pp"] < 0].sort_values("Contribution pp", kind="stable"), "biggest drag"
        if rows.empty:
            return lead + "Nothing is dragging you down today. Every priced holding is up or flat."
    elif q.polarity == "pos":
        rows, kind = c[c["Contribution pp"] > 0].sort_values("Contribution pp", ascending=False, kind="stable"), "biggest lift"
        if rows.empty:
            return lead + "Nothing is lifting you today. Every priced holding is down or flat."
    else:
        rows, kind = _toward(c, _day_direction(mv)), "biggest driver"      # the mover that went the same way as your day
    top = rows.iloc[0]
    out = (f"{lead}Today's {kind} is {top['Symbol']}, which is {move_words(top['Move %'], 1)} and is {top['Share %']:.0f}% of your priced holdings, "
           f"so it moved your portfolio by {top['Contribution pp']:+.2f} percentage points.")
    rest = rows.iloc[1:3]
    if not rest.empty:
        out += " Next: " + join([f"{r['Symbol']} at {r['Contribution pp']:+.2f} points" for _, r in rest.iterrows()]) + "."
    if mv and mv.get("pct") is not None and q.polarity is None:
        out += f" Overall you are {move_words(mv['pct'], 2)} today."
    return out


def a_top(q, ctx):
    m = ctx.merged()
    if m is None or m.empty:
        return NO_DATA
    sh = hl.shares_of_invested(m)
    ranked = sorted(sh.items(), key=lambda kv: kv[1], reverse=True)
    if q.polarity == "neg":
        ranked = ranked[::-1]
    n = q.n or 1
    word = "smallest" if q.polarity == "neg" else "biggest"
    if n == 1:
        s, w = ranked[0]
        out = f"Your {word} position is {s} at {w:.0f}% of your invested money."
        if len(ranked) > 1:
            out += " After that: " + join([f"{a} at {b:.0f}%" for a, b in ranked[1:3]]) + "."
        return out
    return f"Your {word} {n} positions are " + join([f"{a} at {b:.0f}%" for a, b in ranked[:n]]) + "."


def _need_symbol(q, what):
    return f"Which ticker do you mean? For example, ask {what} for NVDA."


def a_shares(q, ctx):
    m = ctx.merged()
    if m is None:
        return NO_DATA
    if not q.symbols:
        return _need_symbol(q, "how many shares")
    parts = []
    for s in q.symbols[:3]:
        r = _held_row(m, s)
        if r is None:
            parts.append(f"You do not hold {s}.")
        else:
            w = hl.shares_of_invested(m).get(s)
            parts.append(f"You own {units_text(float(r['Units']))} {'share' if abs(float(r['Units']) - 1) < 1e-9 else 'shares'} of {s}"
                         + (f", which is {w:.1f}% of your invested money." if w is not None else "."))
    return " ".join(parts)


def a_weight(q, ctx):
    m = ctx.merged()
    if m is None:
        return NO_DATA
    if not q.symbols:
        return _need_symbol(q, "how much of your portfolio")
    sh = hl.shares_of_invested(m)
    parts = [(f"{s} is {sh[s]:.1f}% of your invested money." if s in sh else f"You do not hold {s}.") for s in q.symbols[:3]]
    return " ".join(parts)


def a_gain(q, ctx):
    m = ctx.merged()
    if m is None or m.empty:
        return NO_DATA
    if q.symbols:
        parts = []
        for s in q.symbols[:3]:
            r = _held_row(m, s)
            if r is None:
                parts.append(f"You do not hold {s}.")
            elif pd.isna(r.get("Gain %")):
                parts.append(f"I do not have a purchase price for {s}, so I cannot work out its gain.")
            else:
                parts.append(f"{s} is {move_words(float(r['Gain %']), 1)} since you bought it.")
        return " ".join(parts)
    g = m.dropna(subset=["Gain %"])
    if g.empty:
        return "I do not have purchase prices for your holdings, so I cannot rank their gains."
    worst = q.polarity == "neg"
    g = g.sort_values("Gain %", ascending=worst).head(q.n or 3)
    return (f"Your {'weakest' if worst else 'best'} performers since you bought are "
            + join([f"{r['Symbol']} ({move_words(float(r['Gain %']), 0)})" for _, r in g.iterrows()]) + ".")


def a_spread(q, ctx):
    m = ctx.merged()
    if m is None or m.empty:
        return NO_DATA
    sh = hl.shares_of_invested(m)
    conc = hl.concentration(pd.Series(list(sh.values())))
    ranked = sorted(sh.items(), key=lambda kv: kv[1], reverse=True)
    out = f"You hold {len(sh)} positions. The largest is {ranked[0][0]} at {conc['largest']:.0f}%"
    out += f" and the top five make up {conc['top5']:.0f}%." if len(sh) > 5 else "."
    if conc.get("effective_n"):
        out += f" Because of that, your portfolio behaves like about {conc['effective_n']:.0f} equal-sized positions."
    cls = m.groupby("Class")["Market value"].sum() if "Market value" in m.columns else None
    if cls is not None and cls.sum() > 0:
        tops = (cls / cls.sum() * 100).sort_values(ascending=False).head(3)
        out += " By type: " + join([f"{v:.0f}% {k if k.isupper() else k.lower()}" for k, v in tops.items()]) + "."
    return out


def a_count(q, ctx):
    m = ctx.merged()
    if m is None or m.empty:
        return NO_DATA
    n = int((m["Symbol"] != "?").sum())
    return f"You hold {n} different positions."


def a_status(q, ctx):
    m = ctx.merged() if ctx.unlocked else None
    parts = []
    for s in q.symbols[:3]:
        quote = ctx.quote(s)
        if not quote or not quote.get("c"):
            parts.append(f"I could not get a price for {s} right now.")
            continue
        out = f"{s} is trading at {quote['c']:.2f} dollars"
        if quote.get("dp") is not None:
            out += f", {move_words(quote['dp'], 1)} today"
        out += "."
        w = hl.shares_of_invested(m).get(s) if m is not None and not m.empty else None
        if w is not None:
            out += f" It is {w:.1f}% of your invested money."
        parts.append(out)
    return " ".join(parts) or NO_DATA


def a_market(q, ctx):
    mk = ctx.market()
    if not mk or not mk.get("idx"):
        return NO_DATA
    per = q.period or "1D"
    idx = mk["idx"]
    if q.market_name == "VIX":
        reg = ml.vix_regime(mk.get("vix"))
        return (f"The VIX is {mk['vix']:.1f}, which is {reg[0].lower()}: {reg[1]}." if reg and mk.get("vix") is not None else NO_DATA)
    if q.market_name == "10-year":
        t = mk.get("ten")
        return NO_DATA if not t else f"The 10-year Treasury yield is {t['level']:.2f}%" + (f", {t['m1']:+.2f} points over the past month." if t.get("m1") is not None else ".")
    if q.market_name and q.market_name in idx:
        r = idx[q.market_name].get(per)
        return NO_DATA if r is None else f"The {q.market_name} is {move_words(r * 100, 1)} {PERIOD_WORDS[per]}."
    if q.period and q.period != "1D":
        bits = [f"{n} {move_words(v[per] * 100, 1)}" for n, v in idx.items() if v.get(per) is not None]
        return f"{PERIOD_WORDS[per].capitalize()}: " + join(bits) + "." if bits else NO_DATA
    day = [f"the {n} is {move_words(v['1D'] * 100, 1)}" for n, v in idx.items() if v.get("1D") is not None]
    out = [f"Today {join(day)}."] if day else []
    sp = mk.get("sp") or {}
    if sp.get("vs200") is not None:
        side = "above" if sp["vs200"] >= 0 else "below"
        label = {"up": "an uptrend", "down": "a downtrend", "mixed": "mixed signals"}.get(sp.get("trend"), "")
        out.append(f"The S&P 500 is {abs(sp['vs200']) * 100:.1f}% {side} its 200-day average" + (f", which reads as {label}." if label else "."))
    reg = ml.vix_regime(mk.get("vix"))
    if reg and mk.get("vix") is not None:
        out.append(f"The VIX is {mk['vix']:.1f}, which is {reg[0].lower()}.")
    t = mk.get("ten")
    if t and t.get("level") is not None:
        out.append(f"The 10-year yield is {t['level']:.2f}%.")
    return " ".join(out) or NO_DATA


def a_dividends(q, ctx):
    if not ctx.unlocked:
        return LOCKED
    d = ctx.dividends()
    if not d:
        return NO_DATA
    table, port, proj = d["table"], d["port"], d["proj"]
    t = q.text.lower()
    if q.symbols:
        parts = []
        for s in q.symbols[:3]:
            row = table[(table["Symbol"] == s) & (table["Held"])] if not table.empty else table
            if row.empty:
                parts.append(f"You do not hold {s}.")
                continue
            r = row.iloc[0]
            if r["Status"] != "Pays":
                parts.append(f"{s} does not currently pay a regular dividend.")
                continue
            nxt = r["Next ex-date"]
            parts.append(f"{s} pays {str(r['Pays']).lower()}, a yield of about {r['Yield %']:.1f}% on its value"
                         + (f", with the next ex-dividend date around {pd.Timestamp(nxt):%B} {pd.Timestamp(nxt).day}." if pd.notna(nxt) else "."))
        return " ".join(parts)
    out: list[str] = []
    asks_next = bool(re.search(r"\b(next|when|upcoming|coming|soon|paid|payment|payments)\b", t))
    if asks_next and proj is not None and not proj.empty:
        groups: dict = {}
        for _, r in proj.head(6).iterrows():
            groups.setdefault(r["PayDate"], []).append(r["Symbol"])
        parts = [f"{join(list(dict.fromkeys(syms)))} around {d:%B} {d.day}" for d, syms in list(groups.items())[:2]]
        out.append("Your next payments are expected from " + ", then ".join(parts) + ".")
    if not asks_next or not out:
        if port.get("yield_pct") is not None:
            out.append(f"Your portfolio yields about {port['yield_pct']:.1f}% a year on its value, from {port['payers']} of {port['holdings']} holdings that pay.")
        if port.get("top"):
            out.append(f"{port['top']} supplies {port['top_share']:.0f}% of that income.")
        if proj is not None and not proj.empty:
            by_m = proj.groupby(proj["PayDate"].dt.to_period("M"))["Amount"].sum()
            if len(by_m) >= 2:
                best = by_m.idxmax()
                out.append(f"The busiest month ahead is {best.strftime('%B')}, and income lands in {len(by_m)} of the next 12 months.")
    out.append("These are estimates from today's payout rates.")
    return " ".join(out) if len(out) > 1 else NO_DATA


def a_unknown(q, ctx):
    return ("I did not catch a question I know how to answer. I can cover your portfolio, the market and your dividends. Try: "
            + "; ".join(f"“{e}”" for e in EXAMPLES[:3]) + ".")


ANSWERS = {"help": a_help, "brief": a_brief, "today": a_today, "driver": a_driver, "top": a_top, "shares": a_shares, "weight": a_weight,
           "gain": a_gain, "dividends": a_dividends, "market": a_market, "spread": a_spread, "count": a_count, "status": a_status,
           "unknown": a_unknown}


def answer(q: Query, ctx: Any) -> Reply:
    """Run one question. Never raises: a failure becomes a polite sentence."""
    merged = None
    try:
        merged = ctx.merged() if ctx.unlocked else None
    except Exception:  # noqa: BLE001
        merged = None
    try:
        if q.intent in PERSONAL and not ctx.unlocked:
            text = LOCKED
        else:
            text = ANSWERS[q.intent](q, ctx)
    except Exception:  # noqa: BLE001
        text = NO_DATA
    return Reply(text=text, spoken=_spoken(text, merged, q.symbols), intent=q.intent)


def ask(text: str, ctx: Any) -> Reply:
    """Question in, reply out."""
    merged = None
    try:
        merged = ctx.merged() if ctx.unlocked else None
    except Exception:  # noqa: BLE001
        pass
    extra = []
    try:
        extra = list(getattr(ctx, "watch", []) or [])
    except Exception:  # noqa: BLE001
        pass
    return answer(parse(text, known_symbols(merged, extra)), ctx)
