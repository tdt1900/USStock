"""Market Regime & Breadth Monitor (SPY/QQQ/IWM, VIX/TNX, Stockbee-style Breadth, Sector ETFs)."""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd
from tabulate import tabulate

from common import (
    CACHE_DIR,
    add_indicators,
    fetch_ohlcv_batch,
    load_active_universe,
    load_universe_config,
)


def count_distribution_days(df: pd.DataFrame, window: int = 20) -> int:
    sub = df.tail(window + 1)
    if len(sub) < 2:
        return 0
    pct = sub["Close"].pct_change() * 100.0
    vol_up = sub["Volume"] > sub["Volume"].shift(1)
    dist = (pct <= -0.2) & vol_up
    return int(dist.iloc[1:].sum())


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze US market regime, breadth, and sector ETFs.")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh data download")
    args = parser.parse_args()

    cfg = load_universe_config()
    benchmarks = cfg.get("benchmarks", ["SPY", "QQQ", "IWM"])
    macro_map = cfg.get("macro", {"VIX": "^VIX", "TNX": "^TNX"})
    sector_etfs = cfg.get("sector_etfs", {})
    universe_tickers, _ = load_active_universe()

    all_symbols = benchmarks + list(macro_map.values()) + list(sector_etfs.keys()) + universe_tickers
    ohlcv = fetch_ohlcv_batch(all_symbols, period="1y", interval="1d", use_cache=not args.no_cache, cache_tag="daily1y")

    # 1. Benchmarks
    bench_rows = []
    bench_status = {}
    for sym in benchmarks:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        close = float(last["Close"])
        ema20 = float(last["EMA20"])
        ema21 = float(last["EMA21"])
        sma50 = float(last["SMA50"])
        sma200 = float(last["SMA200"]) if pd.notna(last["SMA200"]) else float("nan")
        dist_days = count_distribution_days(d, 20)
        trend_tag = (
            "多头强势"
            if (close > ema20 and ema20 > sma50)
            else ("震荡整理" if close > sma50 else "弱势破位")
        )
        bench_status[sym] = {
            "close": close,
            "above_20ema": close > ema20,
            "ema20_gt_50sma": ema20 > sma50,
            "above_50sma": close > sma50,
            "dist_days": dist_days,
        }
        bench_rows.append(
            [
                sym,
                f"{close:.2f}",
                f"{float(last['Pct1D']):+.2f}%",
                f"{float(last['Pct5D']):+.2f}%",
                f"{(close / ema20 - 1) * 100:+.2f}%",
                f"{(close / ema21 - 1) * 100:+.2f}%",
                f"{(close / sma50 - 1) * 100:+.2f}%",
                f"{(close / sma200 - 1) * 100:+.2f}%" if pd.notna(sma200) else "N/A",
                dist_days,
                trend_tag,
            ]
        )

    # 2. Macro (VIX & TNX)
    macro_info = {}
    for label, sym in macro_map.items():
        df = ohlcv.get(sym)
        if df is not None and len(df) >= 6:
            val = float(df["Close"].iloc[-1])
            chg5 = (val / float(df["Close"].iloc[-6]) - 1.0) * 100.0
            macro_info[label] = {"value": round(val, 2), "chg_5d_pct": round(chg5, 2)}

    # 3. Internal Breadth (Stockbee-style on active Top 100 universe)
    above_20ema = 0
    above_50sma = 0
    valid_cnt = 0
    pct_matrix = []
    for sym in universe_tickers:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        valid_cnt += 1
        if float(last["Close"]) > float(last["EMA20"]):
            above_20ema += 1
        if float(last["Close"]) > float(last["SMA50"]):
            above_50sma += 1
        pct_matrix.append(d["Pct1D"].tail(12).rename(sym))

    pct_above_20 = (above_20ema / valid_cnt * 100.0) if valid_cnt else 0.0
    pct_above_50 = (above_50sma / valid_cnt * 100.0) if valid_cnt else 0.0

    breadth = {
        "universe_count": valid_cnt,
        "pct_above_20ema": round(pct_above_20, 1),
        "pct_above_50sma": round(pct_above_50, 1),
    }
    if pct_matrix:
        pm = pd.concat(pct_matrix, axis=1)
        up3 = (pm >= 3.0).sum(axis=1)
        dn3 = (pm <= -3.0).sum(axis=1)
        up4 = (pm >= 4.0).sum(axis=1)
        dn4 = (pm <= -4.0).sum(axis=1)
        ratio5_3 = float(up3.tail(5).sum()) / max(1.0, float(dn3.tail(5).sum()))
        ratio10_3 = float(up3.tail(10).sum()) / max(1.0, float(dn3.tail(10).sum()))
        ratio5_4 = float(up4.tail(5).sum()) / max(1.0, float(dn4.tail(5).sum()))
        breadth.update(
            {
                "today_up3": int(up3.iloc[-1]),
                "today_dn3": int(dn3.iloc[-1]),
                "today_up4": int(up4.iloc[-1]),
                "today_dn4": int(dn4.iloc[-1]),
                "ratio_5d_3pct": round(ratio5_3, 2),
                "ratio_10d_3pct": round(ratio10_3, 2),
                "ratio_5d_4pct": round(ratio5_4, 2),
            }
        )

    # 4. Regime Scoring (Green / Yellow / Red)
    spy = bench_status.get("SPY", {})
    qqq = bench_status.get("QQQ", {})
    vix_val = macro_info.get("VIX", {}).get("value", 18.0)
    r5 = breadth.get("ratio_5d_3pct", 1.0)

    if (
        spy.get("above_20ema")
        and qqq.get("above_20ema")
        and spy.get("ema20_gt_50sma")
        and qqq.get("ema20_gt_50sma")
        and pct_above_20 >= 55.0
        and r5 >= 1.1
        and vix_val < 21.0
    ):
        regime = "GREEN (绿灯 · 顺风进攻)"
        max_exposure = "60% ~ 100%（遵循渐进式敞口：先试探仓赚钱再加仓）"
    elif (
        (not spy.get("above_50sma") or not qqq.get("above_50sma"))
        or pct_above_20 < 35.0
        or vix_val >= 23.0
        or (r5 < 0.65 and breadth.get("today_dn4", 0) >= max(10, int(valid_cnt * 0.15)))
    ):
        regime = "RED (红灯 · 逆风防守)"
        max_exposure = "0% ~ 15%（现金为主，停止新开多单，严守止损）"
    else:
        regime = "YELLOW (黄灯 · 震荡分化)"
        max_exposure = "20% ~ 50%（只做前2强势板块的 RS 领涨龙头，快进快出）"

    # 5. Sector ETF Strength Ranking
    spy_df = ohlcv.get("SPY")
    spy_ret20 = float(spy_df["Close"].pct_change(20).iloc[-1] * 100.0) if (spy_df is not None and len(spy_df) > 21) else 0.0
    etf_rows = []
    for sym, name in sector_etfs.items():
        df = ohlcv.get(sym)
        if df is None or len(df) < 65:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        p1 = float(last["Pct1D"])
        p5 = float(last["Pct5D"])
        p20 = float(last["Pct20D"])
        p60 = float(d["Close"].pct_change(60).iloc[-1] * 100.0)
        rs20 = p20 - spy_ret20
        mom_score = 0.35 * p5 + 0.45 * p20 + 0.20 * p60
        etf_rows.append(
            {
                "sym": sym,
                "name": name,
                "p1": p1,
                "p5": p5,
                "p20": p20,
                "p60": p60,
                "rs20": rs20,
                "above20": float(last["Close"]) > float(last["EMA20"]),
                "score": mom_score,
            }
        )
    etf_rows.sort(key=lambda x: x["score"], reverse=True)

    # Save JSON snapshot
    snapshot = {
        "regime": regime,
        "max_exposure": max_exposure,
        "macro": macro_info,
        "breadth": breadth,
        "top_etfs": etf_rows[:5],
    }
    with (CACHE_DIR / "latest_regime.json").open("w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)

    # Print Markdown report
    as_of = spy_df.index[-1].strftime("%Y-%m-%d") if spy_df is not None else "N/A"
    print(f"## 大盘环境与市场宽度报告 ({as_of})\n")
    print(f"- **综合环境判定**: `{regime}`")
    print(f"- **建议仓位上限**: {max_exposure}")
    if "VIX" in macro_info or "TNX" in macro_info:
        v_str = f"VIX={macro_info['VIX']['value']} ({macro_info['VIX']['chg_5d_pct']:+.1f}%/5D)" if "VIX" in macro_info else ""
        t_str = f"US10Y(TNX)={macro_info['TNX']['value']} ({macro_info['TNX']['chg_5d_pct']:+.1f}%/5D)" if "TNX" in macro_info else ""
        print(f"- **宏观风险指标**: {v_str} | {t_str}")

    print("\n### 1. 大盘基准指数结构")
    print(
        tabulate(
            bench_rows,
            headers=["指数", "收盘", "1日", "5日", "距20EMA", "距21EMA", "距50SMA", "距200SMA", "20日派发日", "趋势状态"],
            tablefmt="github",
        )
    )

    print("\n### 2. Top 100 活跃池内部宽度（Stockbee 风格）")
    b_rows = [
        ["站上 20EMA 占比", f"{breadth['pct_above_20ema']}% ({above_20ema}/{valid_cnt})"],
        ["站上 50SMA 占比", f"{breadth['pct_above_50sma']}% ({above_50sma}/{valid_cnt})"],
        ["今日涨跌 ≥3% 家数", f"涨 {breadth.get('today_up3', 0)} / 跌 {breadth.get('today_dn3', 0)}"],
        ["今日涨跌 ≥4% 家数", f"涨 {breadth.get('today_up4', 0)} / 跌 {breadth.get('today_dn4', 0)}"],
        ["5日 / 10日 涨跌≥3% 比值", f"{breadth.get('ratio_5d_3pct', 0)} / {breadth.get('ratio_10d_3pct', 0)}"],
        ["5日 涨跌≥4% 比值", f"{breadth.get('ratio_5d_4pct', 0)}"],
    ]
    print(tabulate(b_rows, headers=["宽度指标", "最新读数"], tablefmt="github"))

    print("\n### 3. 行业 ETF 强弱排名（按综合动量）")
    etf_table = [
        [
            i + 1,
            r["sym"],
            r["name"],
            f"{r['p1']:+.2f}%",
            f"{r['p5']:+.2f}%",
            f"{r['p20']:+.2f}%",
            f"{r['p60']:+.2f}%",
            f"{r['rs20']:+.2f}%",
            "是" if r["above20"] else "否",
        ]
        for i, r in enumerate(etf_rows)
    ]
    print(
        tabulate(
            etf_table,
            headers=["排名", "ETF", "板块", "1日", "5日", "20日", "60日", "20日超额(vs SPY)", "站上20EMA"],
            tablefmt="github",
        )
    )


if __name__ == "__main__":
    main()
