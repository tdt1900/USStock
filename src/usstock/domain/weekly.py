"""Weekly US Top-100 review: Theme Rotation, Missed Winners, RS Leaders, and Next-Week Earnings Map."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd
import yfinance as yf

from usstock.core.io import DAILY_DIR, WEEKLY_DIR, atomic_write_json, read_json
from usstock.domain.universe import (
    build_stock_themes_map,
    compute_theme_resonance,
    load_active_universe,
    load_themes_config,
)
from usstock.market.indicators import detect_setups
from usstock.market.quotes import fetch_ohlcv_batch


def _get_week_focus_symbols(days_back: int = 7) -> set[str]:
    syms: set[str] = set()
    if not DAILY_DIR.exists():
        return syms
    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
    for p in sorted(DAILY_DIR.glob("*.json")):
        if p.stem >= cutoff:
            doc = read_json(p) or {}
            for s in doc.get("focusList", []):
                syms.add(str(s["symbol"]).upper())
    return syms


def _scan_upcoming_earnings(tickers: list[str], themes_map: dict[str, list[str]], horizon_days: int = 10) -> list[dict[str, Any]]:
    today = pd.Timestamp(datetime.now().strftime("%Y-%m-%d"))
    end_dt = today + pd.Timedelta(days=horizon_days)
    hits: list[dict[str, Any]] = []
    for sym in tickers:
        try:
            cal = yf.Ticker(sym).calendar
            if isinstance(cal, dict) and "Earnings Date" in cal:
                dates = cal["Earnings Date"]
                if isinstance(dates, list) and dates:
                    d0 = dates[0]
                    d_str = d0.strftime("%Y-%m-%d") if hasattr(d0, "strftime") else str(d0)
                    ts = pd.Timestamp(d_str)
                    if today <= ts <= end_dt:
                        hits.append(
                            {
                                "date": d_str,
                                "kind": "财报",
                                "symbol": sym,
                                "theme": "/".join(themes_map.get(sym, [])[:2]) or "核心池",
                                "note": f"{(ts - today).days} 天后发布财报",
                            }
                        )
        except Exception:
            continue
    hits.sort(key=lambda r: r["date"])
    return hits


def run_weekly_scan(*, with_earnings: bool = False, use_cache: bool = True, save: bool = True) -> dict[str, Any]:
    """Run weekly review scan and optionally persist data/weekly/YYYY-MM-DD.json."""
    tickers, _ = load_active_universe()
    themes_cfg = load_themes_config()
    themes_map = build_stock_themes_map(themes_cfg)

    ohlcv = fetch_ohlcv_batch(["SPY", "QQQ", "IWM"] + tickers, period="1y", interval="1d", use_cache=use_cache, cache_tag="daily1y")
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY data unavailable.")
    spy_close = spy_df["Close"]
    as_of = spy_df.index[-1].strftime("%Y-%m-%d")

    benchmarks: list[dict[str, Any]] = []
    for b in ("SPY", "QQQ", "IWM"):
        bdf = ohlcv.get(b)
        if bdf is not None and len(bdf) >= 21:
            c = float(bdf["Close"].iloc[-1])
            p5 = (c / float(bdf["Close"].iloc[-6]) - 1.0) * 100.0
            p20 = (c / float(bdf["Close"].iloc[-21]) - 1.0) * 100.0
            benchmarks.append({"symbol": b, "close": round(c, 2), "pct5d": round(p5, 2), "pct20d": round(p20, 2), "trend": "多头" if p20 > 0 else "承压"})

    results_by_sym: dict[str, dict[str, Any]] = {}
    for sym in tickers:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        info = detect_setups(df, spy_close)
        if info:
            info["symbol"] = sym
            info["themes"] = themes_map.get(sym, [])
            results_by_sym[sym] = info

    theme_rows = compute_theme_resonance(results_by_sym, themes_cfg)
    week_focus = _get_week_focus_symbols(7)

    top_movers = sorted(results_by_sym.values(), key=lambda x: x["pct_5d"], reverse=True)[:10]
    missed = [
        {
            "symbol": m["symbol"],
            "pct5d": m["pct_5d"],
            "inFocus": m["symbol"] in week_focus,
            "note": f"形态: {', '.join(m['tags']) or '无'} | 题材: {'/'.join(m['themes'][:2]) or '核心池'}",
        }
        for m in top_movers
    ]

    events = _scan_upcoming_earnings(tickers, themes_map) if with_earnings else []
    top_t = [t["theme"] for t in theme_rows[:3]]
    doc = {
        "date": as_of,
        "summary": f"本周领涨主线：{', '.join(top_t) or '无'}；Top 10 牛股中已覆盖 {sum(1 for m in missed if m['inFocus'])}/10。",
        "benchmarks": benchmarks,
        "themes": [
            {
                "theme": t["theme"],
                "avg5dPct": t["avg_5d"],
                "avg20dPct": t["avg_20d"],
                "above20Pct": t["above20_pct"],
                "leaders": t["leaders"],
            }
            for t in theme_rows[:12]
        ],
        "missedWinners": missed,
        "events": events,
    }
    if save:
        atomic_write_json(WEEKLY_DIR / f"{as_of}.json", doc)
    return doc
