"""Scan active Top-100 Core Moat & High-ADR US stocks for swing setups, RS Blue Dot, AVWAP, and theme resonance."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict

from tabulate import tabulate

from common import (
    CACHE_DIR,
    build_moat_map,
    build_stock_themes_map,
    compute_theme_resonance,
    detect_setups,
    fetch_ohlcv_batch,
    load_active_universe,
    load_themes_config,
    load_universe_config,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan Top-100 Core Moat & High-ADR US stocks for swing setups.")
    parser.add_argument("--top", type=int, default=15, help="Number of top ranked setups to display")
    parser.add_argument("--min-adr", type=float, default=None, help="Enforce minimum ADR20% (default from config: 2.2%)")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh data download")
    args = parser.parse_args()

    cfg = load_universe_config()
    min_adr = args.min_adr if args.min_adr is not None else float(cfg.get("screening_rules", {}).get("min_adr_pct", 2.2))
    moat_map = build_moat_map(cfg)
    tickers, sector_map = load_active_universe()
    # Keep only universe members still present in our curated moat map (cleans out legacy speculative names)
    valid_moat_set = set(moat_map.keys()) | set(sector_map.keys())
    tickers = [t for t in tickers if t in valid_moat_set]

    themes_cfg = load_themes_config()
    stock_themes_map = build_stock_themes_map(themes_cfg)

    ohlcv = fetch_ohlcv_batch(
        ["SPY"] + tickers,
        period="1y",
        interval="1d",
        use_cache=not args.no_cache,
        cache_tag="daily1y",
    )
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("Failed to fetch SPY benchmark data.")
    spy_close = spy_df["Close"]

    results = []
    results_by_sym = {}
    sector_stats = defaultdict(list)

    for sym in tickers:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        moat_tier = moat_map.get(sym, "EMERGING_MOAT")
        info = detect_setups(df, spy_close, moat_tier=moat_tier)
        if not info:
            continue
        info["symbol"] = sym
        info["sector"] = sector_map.get(sym, "其他")
        info["themes"] = stock_themes_map.get(sym, [])
        info["meets_adr"] = bool(info["adr20"] is not None and info["adr20"] >= min_adr)
        results_by_sym[sym] = info
        sector_stats[info["sector"]].append(info)
        if info["meets_adr"]:
            results.append(info)

    # Compute Theme/Mainline Resonance across all tracked stocks, then apply bonus to eligible High-ADR candidates
    theme_rows = compute_theme_resonance(results_by_sym, themes_cfg)
    theme_status_map = {r["theme"]: r["status"] for r in theme_rows}
    for info in results:
        t_statuses = [theme_status_map.get(t, "") for t in info["themes"]]
        if any("强共振主线" in s for s in t_statuses):
            info["score"] = round(info["score"] + 8.0, 1)
            info["theme_resonance"] = "🔥主线共振"
        elif any("资金启动" in s or "局部活跃" in s for s in t_statuses):
            info["score"] = round(info["score"] + 4.0, 1)
            info["theme_resonance"] = "⚡资金启动"
        elif t_statuses and all("弱势退潮" in s for s in t_statuses):
            info["score"] = round(info["score"] - 6.0, 1)
            info["theme_resonance"] = "🧊题材退潮"
        else:
            info["theme_resonance"] = "-"

    results.sort(key=lambda x: (x["score"], x["rs_pct_20d"]), reverse=True)

    with (CACHE_DIR / "latest_scan.json").open("w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    with (CACHE_DIR / "latest_themes.json").open("w", encoding="utf-8") as f:
        json.dump(theme_rows, f, ensure_ascii=False, indent=2)

    as_of = spy_df.index[-1].strftime("%Y-%m-%d")
    print(f"## 护城河高弹性核心池扫描 ({as_of} | 达标 ADR≥{min_adr}% 标的: {len(results)})\n")

    print(f"### 1. 综合评分 Top {args.top} 聚焦候选股（Core/Emerging Moat · ADR≥{min_adr}%）")
    top_rows = []
    for i, r in enumerate(results[: args.top], 1):
        tags_str = ", ".join(r["tags"]) if r["tags"] else "-"
        themes_str = "/".join(r["themes"][:2]) if r["themes"] else r["sector"]
        avwap_str = f"{r['event_avwap_diff']:+.1f}%" if r["event_avwap_diff"] is not None else "N/A"
        moat_badge = "🏰核心" if r.get("moat_tier") == "CORE_MOAT" else "🚀新贵"
        top_rows.append(
            [
                i,
                r["symbol"],
                moat_badge,
                themes_str,
                r["theme_resonance"],
                f"{r['close']:.2f}",
                f"{r['pct_1d']:+.2f}%",
                f"{r['pct_5d']:+.2f}%",
                f"{r['adr20']}%",
                f"{r['rvol']:.2f}x",
                f"{r['dist_ema20_atr']:+.1f}x",
                avwap_str,
                tags_str,
                r["score"],
            ]
        )
    print(
        tabulate(
            top_rows,
            headers=["#", "代码", "壁垒", "所属题材", "题材共振", "现价", "1日", "5日", "ADR20", "RVOL", "距20E(ATR)", "距事件AVWAP", "形态信号", "评分"],
            tablefmt="github",
        )
    )

    print("\n### 2. 题材/主线共振排行榜（已启用小样本防失真保护）")
    th_table = [
        [
            i + 1,
            r["theme"],
            r["status"],
            f"{r['up_today']}/{r['count']} ({r['up_ratio_pct']:.0f}%)",
            f"{r['above20_pct']:.0f}%",
            f"{r['avg_1d']:+.2f}%",
            f"{r['avg_5d']:+.2f}%",
            f"{r['avg_20d']:+.2f}%",
            ", ".join(r["leaders"]),
        ]
        for i, r in enumerate(theme_rows)
    ]
    print(
        tabulate(
            th_table,
            headers=["排名", "题材/主线", "共振状态", "今日上涨比", "站上20EMA%", "1日均涨跌", "5日均涨跌", "20日均涨跌", "题材领涨龙头(5日)"],
            tablefmt="github",
        )
    )

    print("\n### 3. 今日量能异动榜（RVOL Top 10）")
    rvol_sorted = sorted(results, key=lambda x: x["rvol"], reverse=True)[:10]
    rvol_rows = [
        [
            r["symbol"],
            "🏰核心" if r.get("moat_tier") == "CORE_MOAT" else "🚀新贵",
            r["sector"],
            f"{r['close']:.2f}",
            f"{r['pct_1d']:+.2f}%",
            f"{r['gap_pct']:+.2f}%",
            f"{r['rvol']:.2f}x",
            ", ".join(r["tags"]) if r["tags"] else "-",
        ]
        for r in rvol_sorted
    ]
    print(
        tabulate(
            rvol_rows,
            headers=["代码", "壁垒", "板块", "现价", "1日涨跌", "跳空%", "RVOL", "触发信号"],
            tablefmt="github",
        )
    )


if __name__ == "__main__":
    main()
