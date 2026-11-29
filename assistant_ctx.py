"""
Gives the assistant its numbers. This is the glue between the page (which owns the cached network loaders) and
assistant_lib (which only needs small, plain answers). Every method is lazy and remembered, so a question that
only needs today's quotes never touches Yahoo, and a second question reuses what the first one loaded.

Nothing here imports Streamlit: the page hands in the loaders, so this module is tested with fakes.
"""

from __future__ import annotations

from typing import Any, Callable

import pandas as pd

import brief_text as bt
import dividend_lib as dl
import holdings_lib as hl
import market_data as md
import market_lib as ml

MAX_HISTORIES = 20          # same cap as the Dividends page


class PageContext:
    def __init__(self, *, portfolio: dict | None, unlocked: bool, quotes: dict, watch: list[str],
                 fetch_quote: Callable[[str], dict | None], load_core: Callable[[], dict],
                 load_history: Callable[[str], dict], weights: dict | None = None, today: Any = None):
        self.unlocked = bool(unlocked and portfolio)
        self.watch = list(watch or [])
        self._pf = portfolio
        self._quotes = {k: v for k, v in (quotes or {}).items() if v}
        self._fetch_quote = fetch_quote
        self._load_core = load_core
        self._load_history = load_history
        self._weights = weights or {}
        self._today = pd.Timestamp(today) if today is not None else pd.Timestamp.now(tz="America/Chicago").tz_localize(None).normalize()
        self._memo: dict[str, Any] = {}

    def _once(self, key: str, make: Callable[[], Any]):
        if key not in self._memo:
            try:
                self._memo[key] = make()
            except Exception:  # noqa: BLE001 — a failed load becomes "couldn't load that", never a crash
                self._memo[key] = None
        return self._memo[key]

    # ---- your holdings
    def merged(self) -> pd.DataFrame | None:
        return self._pf["merged"] if self.unlocked else None

    def quote(self, symbol: str) -> dict | None:
        if symbol in self._quotes:
            return self._quotes[symbol]
        q = self._once("q:" + symbol, lambda: self._fetch_quote(symbol))
        return q if q and q.get("c") else None

    def contributions(self) -> pd.DataFrame | None:
        if not self.unlocked:
            return None
        return self._once("contrib", lambda: hl.contributions(self._pf["merged"], self._quotes))

    def day_move(self) -> dict | None:
        if not self.unlocked:
            return None
        return self._once("move", lambda: hl.day_change(self._pf["holdings_df"], self._quotes))

    def benchmark(self) -> float | None:
        q = self.quote("SPY")
        return q.get("dp") if q else None

    # ---- the market (no account needed)
    def market(self) -> dict | None:
        def make():
            core = self._load_core()
            closes = {s: r["close"] for s, r in core.items() if not r.get("error") and len(r["close"])}
            idx = {name: ml.period_returns(closes[sym]) for sym, name in md.INDEXES if sym in closes}
            if not idx:
                return None
            vix = float(closes["^VIX"].iloc[-1]) if "^VIX" in closes else None
            ten_s = ml.normalize_yield(closes.get("^TNX"))
            ten = {"level": float(ten_s.iloc[-1]), "m1": ml.level_changes(ten_s)["1M"]} if len(ten_s) else None
            return {"idx": idx, "sp": ml.trend_stats(closes.get("^GSPC")), "vix": vix, "ten": ten, "latest": None}
        return self._once("market", make)

    # ---- dividends (from each holding's own payout history, so no account activity feed is needed)
    def dividends(self) -> dict | None:
        if not self.unlocked:
            return None

        def make():
            merged = self._pf["merged"]
            syms = [s for s in merged["Symbol"] if s and s != "?"][:MAX_HISTORIES]
            hist = {s: self._load_history(s) for s in syms}
            ok = {s: h for s, h in hist.items() if not h.get("error") or h.get("error") == "no history"}
            profiles = {s: dl.dividend_profile(h["divs"], self._today) for s, h in ok.items()}
            shares = {s: float(u) for s, u in zip(merged["Symbol"], merged["Units"]) if pd.notna(u)}
            lags = dl.pay_lags(pd.DataFrame(columns=["Symbol", "Date"]), {s: h["divs"] for s, h in ok.items()})
            proj = dl.project_payments(shares, profiles, self._today, 12, lags)
            table = dl.company_table(merged, pd.Series(dtype=float), profiles)
            return {"table": table, "port": dl.portfolio_income(table), "proj": proj}
        return self._once("divs", make)

    # ---- the written brief, without the slow parts (no news or filings lookups)
    def brief(self) -> list | None:
        if not self.unlocked:
            return None

        def make():
            m = self.day_move() or {"pct": None, "coverage": 0.0}
            return bt.write_brief(
                quotes=self._quotes, weights=self._weights, contrib=self.contributions(), move_pct=m["pct"], coverage=m["coverage"],
                benchmark_pct=self.benchmark(), earnings=None, earnings_days=7, shifts={}, news={}, filings={}, threshold=2.0,
                conc=hl.concentration(self._pf["merged"]["Weight %"]), held=True)
        return self._once("brief", make)
