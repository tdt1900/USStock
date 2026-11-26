"""Weekly US Top-100 review: Theme Rotation, Missed Top-10 Winners, Weekly RS Leaders, and Next-Week Earnings Map."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf
from tabulate import tabulate

PROJECT_ROOT = Path(__file__).resolve().parents[4]
SHARED_SCRIPTS = PROJECT_ROOT / ".agents" / "skills" / "us-swing-review" / "scripts"
sys.path.insert(0, str(SHARED_SCRIPTS))

from common import (  # noqa: E402
    DATA_DIR,
    build_stock_themes_map,
    compute_theme_resonance,
    detect_setups,
    fetch_ohlcv_batch,
    load_active_universe,
    load_themes_config,
)

DAILY_DIR = DATA_DIR / "daily"
WEEKLY_DIR = PROJECT_ROOT / "weekly"
WEEKLY_DIR.mkdir(parents=True, exist_ok=True)


def get_week_focus_symbols(days_back: int = 7) -> set[str]:
    syms: set[str] = set()
    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
    for p in sorted(DAILY_DIR.glob("*.json")):
        if p.stem >= cutoff:
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                for s in doc.get("focusList", []):
                    syms.add(s["symbol"].upper())
            except Exception:
                continue
    return syms


def scan_upcoming_earnings(tickers: list[str], themes_map: dict[str, list[str]], horizon_days: int = 10) -> list[list]:
    """Scan upcoming earnings within next horizon_days calendar days (best-effort)."""
    today = pd.Timestamp(datetime.now().strftime("%Y-%m-%d"))
    end_dt = today + pd.Timedelta(days=horizon_days)
    hits = []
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
                        th = "/".join(themes_map.get(sym, [])[:2]) or "未分类"
                        hits.append([d_str, sym, th, f"{(ts - today).days} 天后"])
        except Exception:
            continue
    hits.sort(key=lambda r: r[0])
    return hits


def main() -> None:
    parser = argparse.ArgumentParser(description="Run US Top-100 weekly review and upcoming earnings scan.")
    parser.add_argument("--with-earnings", action="store_true", help="Query yfinance calendar for next-10d earnings (slower, needs network)")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh OHLCV download")
    args = parser.parse_args()

    tickers, sector_map = load_active_universe()
    themes_cfg = load_themes_config()
    themes_map = build_stock_themes_map(themes_cfg)

    ohlcv = fetch_ohlcv_batch(
        ["SPY", "QQQ", "IWM"] + tickers,
        period="1y",
        interval="1d",
        use_cache=not args.no_cache,
        cache_tag="daily1y",
    )
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY data unavailable.")
    spy_close = spy_df["Close"]
    as_of = spy_df.index[-1].strftime("%Y-%m-%d")

    results = []
    results_by_sym = {}
    for sym in tickers:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        info = detect_setups(df, spy_close)
        if not info:
            continue
        info["symbol"] = sym
        info["sector"] = sector_map.get(sym, "其他")
        info["themes"] = themes_map.get(sym, [])
        results.append(info)
        results_by_sym[sym] = info

    theme_rows = compute_theme_resonance(results_by_sym, themes_cfg)
    week_focus = get_week_focus_symbols(7)

    print(f"## 美股 Top 100 周度复盘扫描 ({as_of})\n")

    # 1. Benchmark weekly summary
    b_rows = []
    for b in ["SPY", "QQQ", "IWM"]:
        bdf = ohlcv.get(b)
        if bdf is not None and len(bdf) >= 21:
            c = float(bdf["Close"].iloc[-1])
            p5 = (c / float(bdf["Close"].iloc[-6]) - 1.0) * 100.0
            p20 = (c / float(bdf["Close"].iloc[-21]) - 1.0) * 100.0
            b_rows.append([b, f"{c:.2f}", f"{p5:+.2f}%", f"{p20:+.2f}%"])
    print("### 1. 指数周度表现")
    print(tabulate(b_rows, headers=["指数", "周末收盘", "本周(5D)", "近月(20D)"], tablefmt="github"))

    # 2. Weekly Top 5 & Bottom 5 Themes
    print("\n### 2. 本周题材主线强弱分化（Top 6 vs Bottom 5）")
    by_5d = sorted(theme_rows, key=lambda r: r["avg_5d"], reverse=True)
    show_themes = by_5d[:6] + by_5d[-5:]
    t_table = [
        [r["theme"], r["status"], f"{r['above20_pct']:.0f}%", f"{r['avg_5d']:+.2f}%", f"{r['avg_20d']:+.2f}%", ", ".join(r["leaders"])]
        for r in show_themes
    ]
    print(tabulate(t_table, headers=["题材/主线", "状态", "站上20EMA%", "本周5D均涨", "20D均涨", "核心领涨"], tablefmt="github"))

    # 3. Missed Winners Post-Analysis (Top 10 Weekly Gainers)
    print("\n### 3. 本周 Top 10 领涨牛股复盘（检验 Focus List 捕获率）")
    top_gainers = sorted(results, key=lambda x: x["pct_5d"], reverse=True)[:10]
    g_rows = [
        [
            i + 1,
            x["symbol"],
            "/".join(x["themes"][:2]) or x["sector"],
            f"${x['close']:.2f}",
            f"{x['pct_5d']:+.2f}%",
            f"{x['pct_20d']:+.2f}%",
            f"{x['rvol']:.2f}x",
            ", ".join(x["tags"]) or "-",
            "✅ 已捕获" if x["symbol"] in week_focus else "👀 本周未入池",
        ]
        for i, x in enumerate(top_gainers)
    ]
    print(tabulate(g_rows, headers=["#", "代码", "题材", "现价", "本周5D", "20D", "RVOL", "形态信号", "捕获状态"], tablefmt="github"))

    # 4. Next-Week Watchlist (High RS + Healthy Distance to 20EMA <= 1.8 ATR)
    print("\n### 4. 下周低乖离强 RS 备选池（距20EMA ≤ 1.8x ATR 且站上20EMA）")
    ready = [x for x in results if x["above_20ema"] and x["dist_ema20_atr"] <= 1.8]
    ready.sort(key=lambda x: (x["score"], x["rs_pct_20d"]), reverse=True)
    r_rows = [
        [
            x["symbol"],
            "/".join(x["themes"][:2]) or x["sector"],
            f"${x['close']:.2f}",
            f"{x['pct_5d']:+.2f}%",
            f"{x['adr20']}%",
            f"{x['dist_ema20_atr']:+.1f}x",
            f"{x['rs_pct_20d']:+.1f}%",
            ", ".join(x["tags"]) or "-",
        ]
        for x in ready[:10]
    ]
    print(tabulate(r_rows, headers=["代码", "题材", "现价", "5D", "ADR20", "距20EMA(ATR)", "20D超额RS", "信号"], tablefmt="github"))

    # 5. Optional Upcoming Earnings Map
    if args.with_earnings:
        print("\n### 5. 未来 10 天 Top 100 重点财报日历（联动与避雷）")
        hits = scan_upcoming_earnings(tickers[:40], themes_map, horizon_days=10)
        if hits:
            print(tabulate(hits, headers=["财报日", "代码", "所属题材", "倒计时"], tablefmt="github"))
        else:
            print("未来 10 天内未检索到前 40 活跃股财报（请结合 search_web 核查完整财报周历）。")


if __name__ == "__main__":
    main()
