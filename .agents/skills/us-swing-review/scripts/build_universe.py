"""Build and refresh the active Top-100 US Core Moat & High-ADR (>=2.2%) universe."""

from __future__ import annotations

import argparse
import json
from datetime import datetime

import pandas as pd
import yfinance as yf
from tabulate import tabulate

from common import (
    CACHE_DIR,
    DATA_DIR,
    add_indicators,
    build_moat_map,
    build_sector_map,
    fetch_ohlcv_batch,
    load_universe_config,
)

FUND_CACHE_PATH = CACHE_DIR / "fundamentals.json"


def fetch_fundamentals_snapshot(symbols: list[str]) -> dict[str, dict]:
    """Optional fundamental moat sanity check (gross margin, revenue growth, operating margin)."""
    cached: dict[str, dict] = {}
    if FUND_CACHE_PATH.exists():
        try:
            cached = json.loads(FUND_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cached = {}

    for sym in symbols:
        if sym in cached:
            continue
        try:
            info = yf.Ticker(sym).info or {}
            cached[sym] = {
                "grossMargins": info.get("grossMargins"),
                "revenueGrowth": info.get("revenueGrowth"),
                "operatingMargins": info.get("operatingMargins"),
                "returnOnEquity": info.get("returnOnEquity"),
            }
        except Exception:
            continue

    if cached:
        FUND_CACHE_PATH.write_text(json.dumps(cached, ensure_ascii=False, indent=2), encoding="utf-8")
    return cached


def main() -> None:
    parser = argparse.ArgumentParser(description="Build active Top-100 US Core Moat & High-ADR universe.")
    parser.add_argument("--top-n", type=int, default=None, help="Number of stocks to keep (default from config)")
    parser.add_argument("--min-adr", type=float, default=None, help="Minimum 20-day ADR% filter (default 2.2%)")
    parser.add_argument("--min-dvol", type=float, default=None, help="Minimum 20-day avg dollar volume in $M (default $80M)")
    parser.add_argument("--check-fundamentals", action="store_true", help="Fetch/verify gross margin & growth fundamentals")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh download")
    args = parser.parse_args()

    cfg = load_universe_config()
    rules = cfg.get("screening_rules", {})
    top_n = args.top_n or int(rules.get("top_n", 100))
    min_price = float(rules.get("min_price", 20.0))
    min_adr = args.min_adr if args.min_adr is not None else float(rules.get("min_adr_pct", 2.2))
    min_dvol_m = args.min_dvol if args.min_dvol is not None else float(rules.get("min_dollar_vol_m", 80.0))

    sector_map = build_sector_map(cfg)
    moat_map = build_moat_map(cfg)
    candidates = list(dict.fromkeys(sector_map.keys()))
    print(f"Fetching 3mo daily data for {len(candidates)} Core/Emerging Moat candidates...")

    ohlcv = fetch_ohlcv_batch(
        ["SPY"] + candidates,
        period="3mo",
        interval="1d",
        use_cache=not args.no_cache,
        cache_tag="universe",
    )
    spy_df = ohlcv.get("SPY")
    spy_ret20 = (
        float(spy_df["Close"].pct_change(20).iloc[-1] * 100.0)
        if (spy_df is not None and len(spy_df) >= 21)
        else 0.0
    )

    fund_map = fetch_fundamentals_snapshot(candidates) if args.check_fundamentals else {}

    rows = []
    excluded_low_adr = []
    excluded_low_liq = []
    excluded_weak_fund = []

    for sym in candidates:
        df = ohlcv.get(sym)
        if df is None or len(df) < 25:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        close = float(last["Close"])
        adr20 = float(last["ADR20"]) if pd.notna(last["ADR20"]) else 0.0
        dv20_m = (float(last["DollarVol20"]) / 1e6) if pd.notna(last["DollarVol20"]) else 0.0
        vol20_m = (float(last["VolSMA20"]) / 1e6) if pd.notna(last["VolSMA20"]) else 0.0
        pct20 = float(last["Pct20D"]) if pd.notna(last["Pct20D"]) else 0.0
        rs20 = round(pct20 - spy_ret20, 2)
        moat_tier = moat_map.get(sym, "EMERGING_MOAT")

        if close < min_price:
            continue
        if dv20_m < min_dvol_m:
            excluded_low_liq.append((sym, round(dv20_m, 1)))
            continue
        if adr20 < min_adr:
            excluded_low_adr.append((sym, round(adr20, 2), round(dv20_m, 1)))
            continue

        # Optional fundamental guard for EMERGING_MOAT: reject negative revenue growth + deep negative operating margin
        f_info = fund_map.get(sym, {})
        if moat_tier == "EMERGING_MOAT" and f_info:
            rev_g = f_info.get("revenueGrowth")
            op_m = f_info.get("operatingMargins")
            if (rev_g is not None and rev_g < -0.05) and (op_m is not None and op_m < -0.10):
                excluded_weak_fund.append(sym)
                continue

        # Rank score balances institutional liquidity, moat quality, and 20D relative strength
        moat_bonus = 15.0 if moat_tier == "CORE_MOAT" else 6.0
        liq_score = min(40.0, (dv20_m / 250.0) * 10.0)
        rank_score = round(moat_bonus + liq_score + max(-15.0, min(20.0, rs20 * 0.5)), 2)

        rows.append(
            {
                "symbol": sym,
                "sector": sector_map.get(sym, "其他"),
                "moat_tier": moat_tier,
                "close": round(close, 2),
                "dollar_vol20_m": round(dv20_m, 1),
                "vol20_m": round(vol20_m, 2),
                "adr20_pct": round(adr20, 2),
                "pct_20d": round(pct20, 2),
                "rs_20d": rs20,
                "rank_score": rank_score,
            }
        )

    rows.sort(key=lambda r: (r["rank_score"], r["dollar_vol20_m"]), reverse=True)
    selected = rows[:top_n]

    out_json = DATA_DIR / "active_top100.json"
    out_csv = DATA_DIR / "active_top100.csv"
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(selected),
        "min_price": min_price,
        "min_adr_pct": min_adr,
        "min_dollar_vol_m": min_dvol_m,
        "stocks": selected,
    }
    with out_json.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    pd.DataFrame(selected).to_csv(out_csv, index=False)

    core_cnt = sum(1 for r in selected if r["moat_tier"] == "CORE_MOAT")
    emerg_cnt = len(selected) - core_cnt
    print(f"\nSaved {len(selected)} Core/Emerging Moat High-ADR stocks -> {out_json}")
    print(f"Moat Mix: CORE_MOAT={core_cnt} | EMERGING_MOAT={emerg_cnt}")
    if excluded_low_adr:
        print(
            f"Excluded {len(excluded_low_adr)} low-ADR stocks (< {min_adr}%): "
            + ", ".join(f"{s}({a}%)" for s, a, _ in excluded_low_adr[:15])
        )
    if excluded_low_liq:
        print(
            f"Excluded {len(excluded_low_liq)} thin-liquidity stocks (< ${min_dvol_m}M/d): "
            + ", ".join(f"{s}(${v}M)" for s, v in excluded_low_liq[:10])
        )
    if excluded_weak_fund:
        print(f"Excluded weak-fundamental names: {', '.join(excluded_weak_fund)}")

    sec_counts = pd.Series([r["sector"] for r in selected]).value_counts()
    print("\n### 板块入选分布")
    print(tabulate(sec_counts.reset_index().values.tolist(), headers=["板块", "入选数"], tablefmt="github"))

    print("\n### 护城河 + 活跃度综合排序 Top 15")
    top15 = [
        [
            i + 1,
            r["symbol"],
            "🏰核心" if r["moat_tier"] == "CORE_MOAT" else "🚀新贵",
            r["sector"],
            r["close"],
            f"${r['dollar_vol20_m']:,.1f}M",
            f"{r['adr20_pct']}%",
            f"{r['rs_20d']:+.1f}%",
        ]
        for i, r in enumerate(selected[:15])
    ]
    print(tabulate(top15, headers=["#", "代码", "护城河", "板块", "现价", "20日均成交额", "ADR20%", "20D超额RS"], tablefmt="github"))


if __name__ == "__main__":
    main()
