"""Pre-populate a structured data/daily/YYYY-MM-DD.json (v1.1) with Position Verdicts, Open Heat Gate & ToS Orders."""

from __future__ import annotations

import argparse
import json
from typing import Optional

from common import CACHE_DIR, DATA_DIR, add_indicators, build_moat_map, fetch_ohlcv_batch, load_universe_config
from position_manager import evaluate_portfolio, load_positions_config
from tos_helper import build_tos_order_plan, export_tos_watchlist

DAILY_DIR = DATA_DIR / "daily"
DAILY_DIR.mkdir(parents=True, exist_ok=True)


def find_prev_daily_json(curr_date: str) -> Optional[dict]:
    files = sorted(DAILY_DIR.glob("*.json"))
    prev_files = [p for p in files if p.stem < curr_date]
    for p in reversed(prev_files):
        try:
            with p.open("r", encoding="utf-8") as f:
                d = json.load(f)
            if d.get("mode") == "closing":
                return d
        except Exception:
            continue
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate draft daily review JSON (v1.1) with Positions & ToS orders.")
    parser.add_argument("--date", default=None, help="Target trading date YYYY-MM-DD (default: latest SPY bar)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing daily JSON")
    args = parser.parse_args()

    regime_path = CACHE_DIR / "latest_regime.json"
    scan_path = CACHE_DIR / "latest_scan.json"
    themes_path = CACHE_DIR / "latest_themes.json"
    if not (regime_path.exists() and scan_path.exists() and themes_path.exists()):
        raise RuntimeError("Please run market_regime.py and stock_scanner.py first to populate cache snapshots.")

    regime_snap = json.loads(regime_path.read_text(encoding="utf-8"))
    scan_snap = json.loads(scan_path.read_text(encoding="utf-8"))
    themes_snap = json.loads(themes_path.read_text(encoding="utf-8"))

    cfg = load_universe_config()
    min_adr = float(cfg.get("screening_rules", {}).get("min_adr_pct", 2.2))
    moat_map = build_moat_map(cfg)
    benchmarks_syms = cfg.get("benchmarks", ["SPY", "QQQ", "IWM"])

    pos_cfg = load_positions_config()
    held_syms = [str(x["symbol"]).upper() for x in pos_cfg.get("positions", [])]

    ohlcv = fetch_ohlcv_batch(
        benchmarks_syms + held_syms,
        period="1y",
        interval="1d",
        use_cache=True,
        cache_tag="daily1y",
    )
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY benchmark data unavailable.")
    as_of = args.date or spy_df.index[-1].strftime("%Y-%m-%d")

    out_path = DAILY_DIR / f"{as_of}.json"
    if out_path.exists() and not args.overwrite:
        print(f"Daily JSON already exists: {out_path} (use --overwrite to regenerate)")
        return

    prev_doc = find_prev_daily_json(as_of)
    prev_regime = prev_doc["regime"]["status"] if prev_doc else None
    prev_mainline_map = {m["theme"]: m["currStatus"] for m in prev_doc.get("mainlines", [])} if prev_doc else {}

    raw_regime = str(regime_snap.get("regime", "YELLOW"))
    r_code = "GREEN" if raw_regime.startswith("GREEN") else ("RED" if raw_regime.startswith("RED") else "YELLOW")
    macro = regime_snap.get("macro", {})
    breadth = regime_snap.get("breadth", {})

    # Evaluate current positions first (Priority #1: manage what you own!)
    port_report = evaluate_portfolio(pos_cfg, ohlcv, spy_df["Close"], regime_status=r_code, as_of_date=as_of)
    port_sum = port_report["summary"]
    pos_actions = port_report["positions"]
    can_open_new = port_sum["canOpenNew"]

    # Benchmarks
    bench_list = []
    for sym in benchmarks_syms:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        close = float(last["Close"])
        ema20 = float(last["EMA20"])
        sma50 = float(last["SMA50"])
        sma200 = float(last["SMA200"]) if last["SMA200"] == last["SMA200"] else None
        sub = d.tail(21)
        dist_days = int(((sub["Close"].pct_change() * 100.0 <= -0.2) & (sub["Volume"] > sub["Volume"].shift(1))).iloc[1:].sum())
        trend = "多头强势" if (close > ema20 and ema20 > sma50) else ("震荡整理" if close > sma50 else "弱势破位")
        bench_list.append(
            {
                "symbol": sym,
                "close": round(close, 2),
                "pct1d": round(float(last["Pct1D"]), 2),
                "pct5d": round(float(last["Pct5D"]), 2),
                "vs20emaPct": round((close / ema20 - 1) * 100, 2),
                "vs50smaPct": round((close / sma50 - 1) * 100, 2),
                "vs200smaPct": round((close / sma200 - 1) * 100, 2) if sma200 else None,
                "distDays": dist_days,
                "trend": trend,
            }
        )

    sector_etfs = [
        {
            "symbol": e["sym"],
            "name": e["name"],
            "pct1d": round(e["p1"], 2),
            "pct5d": round(e["p5"], 2),
            "pct20d": round(e["p20"], 2),
            "rs20vsSpy": round(e["rs20"], 2),
            "above20ema": bool(e["above20"]),
        }
        for e in regime_snap.get("top_etfs", [])
    ]

    # Auto-classify active mainlines vs fading themes (with small-sample guard)
    mainlines = []
    fading = []
    t1_used = 0
    t2_used = 0
    default_part = "跟踪" if can_open_new else "观察"

    for r in themes_snap:
        st = r["status"]
        cnt = int(r.get("count", 0))
        if "强共振主线" in st or "资金启动" in st or "局部活跃" in st:
            if t1_used < 2 and "强共振主线" in st and cnt >= 4:
                tier = "T1"
                t1_used += 1
            elif t2_used < 2 and "强共振主线" in st and cnt >= 4:
                tier = "T2"
                t2_used += 1
            else:
                tier = "脉冲" if ("资金启动" in st or "局部活跃" in st) else "伴生"
            mainlines.append(
                {
                    "theme": r["theme"],
                    "tier": tier,
                    "stage": "发酵" if "强共振主线" in st else "启动",
                    "prevStatus": prev_mainline_map.get(r["theme"], "—"),
                    "currStatus": "延续",
                    "resonanceStatus": st,
                    "upTodayRatio": f"{r['up_today']}/{cnt} ({r['up_ratio_pct']:.0f}%)",
                    "above20Pct": r["above20_pct"],
                    "avg5dPct": r["avg_5d"],
                    "avg20dPct": r["avg_20d"],
                    "leaders": r["leaders"],
                    "catalyst": "待 Agent 检索补充催化消息",
                    "participation": "观察" if (not can_open_new or tier in ("伴生", "脉冲")) else default_part,
                    "keyValidation": "核心龙头维持 20EMA 之上且成交量温和放大",
                    "falsification": "龙头放量跌破 20EMA 且题材内半数以上转弱",
                }
            )
        elif "弱势退潮" in st and len(fading) < 6:
            fading.append(
                {
                    "theme": r["theme"],
                    "subStage": "退潮·深退" if r["avg_20d"] <= -15 else "退潮·初退",
                    "above20Pct": r["above20_pct"],
                    "avg5dPct": r["avg_5d"],
                    "avg20dPct": r["avg_20d"],
                    "reason": "资金高低切",
                    "capitalFlowTo": "防御消费与高壁垒医疗",
                    "riskHint": "严禁左侧接飞刀，等待板块重新站上 20EMA",
                }
            )

    # Strict A+ Focus List selection: ADR >= 2.2% & constructive tags
    eligible_scan = [
        x for x in scan_snap
        if (x.get("adr20") or 0.0) >= min_adr and (x.get("tags") or x.get("uptrend"))
    ]
    max_focus = 4 if r_code == "RED" else 6
    focus_list = []
    for item in eligible_scan[:max_focus]:
        sym = item["symbol"]
        close_p = float(item["close"])
        adr = float(item["adr20"] or 3.0)
        dist_atr = float(item["dist_ema20_atr"])
        raw_stop = float(item.get("swing_stop") or round(close_p * (1.0 - min(adr, 4.5) / 100.0), 2))
        # Ensure stop width <= 1.15x ADR for clean risk/reward
        max_stop_dist = close_p * (1.15 * adr / 100.0)
        stop_p = round(max(raw_stop, close_p - max_stop_dist), 2)
        if stop_p >= close_p:
            stop_p = round(close_p * (1.0 - adr / 100.0), 2)

        tos_plan = build_tos_order_plan(
            symbol=sym,
            close=close_p,
            adr20_pct=adr,
            dist_ema20_atr=dist_atr,
            ema10=float(item.get("ema10") or close_p),
            ema20=float(item.get("ema20") or close_p),
            pivot_high=item.get("pivot_high"),
            stop_price=stop_p,
            equity=port_sum["accountEquity"],
            risk_pct=port_sum["defaultRiskPct"],
            remaining_heat_pct=port_sum["remainingHeatPct"],
            max_single_pos_pct=port_sum["maxSinglePosPct"],
            lock_profit_r=port_sum["lockProfitR"],
            can_open_new=can_open_new,
        )

        is_extended = dist_atr > 2.0
        part = "跟踪" if (can_open_new and not is_extended) else "观察"
        if is_extended:
            plan_txt = f"距 20EMA 已达 {dist_atr:+.1f}x ATR，严禁追高！等缩量回踩 10/20EMA (${tos_plan['entryTrigger']:.2f}) 企稳低吸"
        else:
            plan_txt = f"关注突破 ${tos_plan['entryTrigger']:.2f} (ToS Stop-Limit 上限 ${tos_plan['limitCap']:.2f})，达 +{port_sum['lockProfitR']:.1f}R (${tos_plan['lockTargetPrice']:.2f}) 减半推保本"

        focus_list.append(
            {
                "symbol": sym,
                "moatTier": item.get("moat_tier") or moat_map.get(sym, "CORE_MOAT"),
                "themes": item.get("themes", []),
                "themeResonance": item.get("theme_resonance", "-"),
                "close": close_p,
                "pct1d": item["pct_1d"],
                "pct5d": item["pct_5d"],
                "adr20Pct": adr,
                "rvol": item["rvol"],
                "dist20emaAtr": dist_atr,
                "eventAvwapDiffPct": item.get("event_avwap_diff"),
                "setups": item.get("tags", []),
                "participation": part,
                "entryPlan": plan_txt,
                "stopPrice": tos_plan["stopPrice"],
                "stopVsAdr": tos_plan["stopVsAdr"],
                "catalyst": "待 Agent 检索补充催化",
                "riskWarning": "所属题材整体偏弱，注意孤狼补跌风险" if "退潮" in item.get("theme_resonance", "") else None,
                "tosOrder": tos_plan,
            }
        )

    export_tos_watchlist(held_syms, [x["symbol"] for x in focus_list])

    high_rvol = [
        {
            "symbol": x["symbol"],
            "theme": (x["themes"][0] if x.get("themes") else x.get("sector", "其他")),
            "close": x["close"],
            "pct1d": x["pct_1d"],
            "gapPct": x["gap_pct"],
            "rvol": x["rvol"],
            "note": ", ".join(x.get("tags", [])) or "放量异动，待核查消息面",
        }
        for x in sorted(scan_snap, key=lambda z: z["rvol"], reverse=True)[:6]
    ]

    opening_order = [f"{p['symbol']}（持仓优先：{p['verdictLabel']}）" for p in pos_actions]
    opening_order.extend([f"{x['symbol']}（{x['participation']}）" for x in focus_list[: max(1, 5 - len(opening_order))]])

    draft = {
        "schemaVersion": "1.1",
        "date": as_of,
        "mode": "closing",
        "subtitle": f"美股护城河高弹性核心池收盘定版 · {as_of} · ToS 风控工作台 (ADR≥{min_adr}%)",
        "portfolioSummary": port_sum,
        "positionActions": pos_actions,
        "regime": {
            "status": r_code,
            "prevStatus": prev_regime,
            "label": raw_regime,
            "maxExposure": regime_snap.get("max_exposure", ""),
            "vix": macro.get("VIX", {}).get("value", 0.0),
            "vixChg5dPct": macro.get("VIX", {}).get("chg_5d_pct"),
            "tnx": macro.get("TNX", {}).get("value", 0.0),
            "tnxChg5dPct": macro.get("TNX", {}).get("chg_5d_pct"),
            "breadthAbove20Pct": breadth.get("pct_above_20ema", 0.0),
            "breadthAbove50Pct": breadth.get("pct_above_50sma", 0.0),
            "ratio5d3Pct": breadth.get("ratio_5d_3pct", 0.0),
            "ratio10d3Pct": breadth.get("ratio_10d_3pct", 0.0),
            "up3Count": breadth.get("today_up3", 0),
            "dn3Count": breadth.get("today_dn3", 0),
        },
        "benchmarks": bench_list,
        "sectorEtfs": sector_etfs,
        "marketFeatures": [
            {
                "label": "大盘红绿灯与 Open Heat 风险阀门",
                "body": f"当前环境 {raw_regime}；{port_sum['gateNote']}",
                "callout": "danger" if r_code == "RED" else ("warning" if not can_open_new else "success"),
            }
        ],
        "mainlines": mainlines[:6],
        "fadingThemes": fading,
        "focusList": focus_list,
        "avoidWarnings": [],
        "highRvolWatch": high_rvol,
        "nextDayPlan": {
            "openingOrder": opening_order,
            "exposureNote": f"{regime_snap.get('max_exposure', '')} | {port_sum['gateNote']}",
            "keyTriggers": [
                "优先执行手上持仓的止损/减半推保本指令，已推保本的无风险底仓继续顺势持有",
                "观察 SPY/QQQ 相对 10EMA/20EMA 表现及 VIX 是否回落",
            ],
        },
        "conclusion": {
            "summary": "待 Agent 结合催化消息完善总结。",
            "diffFromPrevDay": f"上一收盘日环境: {prev_regime}" if prev_regime else "首份结构化日复盘档案，无前日对照。",
        },
    }

    out_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated draft daily review JSON (v1.1) -> {out_path}")


if __name__ == "__main__":
    main()
