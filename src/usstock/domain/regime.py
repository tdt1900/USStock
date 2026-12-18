"""Market regime & Stockbee-style breadth evaluator + SSOT daily draft generator."""

from __future__ import annotations

from typing import Any

import pandas as pd

from usstock.core.io import CACHE_DIR, DAILY_DIR, atomic_write_json
from usstock.domain.positions import evaluate_portfolio, load_positions_config
from usstock.domain.tos import build_tos_order_plan, export_tos_watchlist
from usstock.domain.universe import (
    build_moat_map,
    build_stock_themes_map,
    compute_theme_resonance,
    load_active_universe,
    load_themes_config,
    load_universe_config,
)
from usstock.market.earnings import fetch_earnings_days_map
from usstock.market.indicators import add_indicators, detect_setups
from usstock.market.quotes import fetch_ohlcv_batch


def count_distribution_days(df: pd.DataFrame, window: int = 20) -> int:
    sub = df.tail(window + 1)
    if len(sub) < 2:
        return 0
    pct = sub["Close"].pct_change() * 100.0
    dist = (pct <= -0.2) & (sub["Volume"] > sub["Volume"].shift(1))
    return int(dist.iloc[1:].sum())


def _score_regime(spy: dict[str, Any], qqq: dict[str, Any], pct20: float, vix: float, r5: float, dn4: int, valid_cnt: int) -> tuple[str, str, str]:
    if (
        spy.get("above_20ema")
        and qqq.get("above_20ema")
        and spy.get("ema20_gt_50sma")
        and qqq.get("ema20_gt_50sma")
        and pct20 >= 55.0
        and r5 >= 1.1
        and vix < 21.0
    ):
        return "GREEN", "GREEN (绿灯 · 顺风进攻)", "60% ~ 100%（渐进式敞口，先试探仓赚钱再加仓）"
    if (
        (not spy.get("above_50sma") or not qqq.get("above_50sma"))
        or pct20 < 35.0
        or vix >= 23.0
        or (r5 < 0.65 and dn4 >= max(10, int(valid_cnt * 0.15)))
    ):
        return "RED", "RED (红灯 · 逆风防守)", "0% ~ 15%（现金为主，停止新开多单，严守止损）"
    return "YELLOW", "YELLOW (黄灯 · 震荡分化)", "20% ~ 50%（只做前2强势板块的 RS 领涨龙头，快进快出）"


def compute_market_regime(ohlcv: dict[str, pd.DataFrame], *, save_cache: bool = True) -> dict[str, Any]:
    cfg = load_universe_config()
    benchmarks = cfg.get("benchmarks", ["SPY", "QQQ", "IWM"])
    macro_map = cfg.get("macro", {"VIX": "^VIX", "TNX": "^TNX"})
    sector_etfs = cfg.get("sector_etfs", {})
    universe_tickers, _ = load_active_universe()

    bench_list: list[dict[str, Any]] = []
    bench_status: dict[str, dict[str, Any]] = {}
    for sym in benchmarks:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        close, ema20, sma50 = float(last["Close"]), float(last["EMA20"]), float(last["SMA50"])
        dist = count_distribution_days(d, 20)
        trend = "多头强势" if (close > ema20 and ema20 > sma50) else ("震荡整理" if close > sma50 else "弱势破位")
        bench_status[sym] = {"above_20ema": close > ema20, "ema20_gt_50sma": ema20 > sma50, "above_50sma": close > sma50}
        bench_list.append(
            {
                "symbol": sym,
                "close": round(close, 2),
                "pct1d": round(float(last["Pct1D"]), 2),
                "pct5d": round(float(last["Pct5D"]), 2),
                "vs20emaPct": round((close / ema20 - 1.0) * 100.0, 2),
                "vs50smaPct": round((close / sma50 - 1.0) * 100.0, 2),
                "distDays": dist,
                "trend": trend,
            }
        )

    macro: dict[str, dict[str, float]] = {}
    for label, sym in macro_map.items():
        df = ohlcv.get(sym)
        if df is not None and len(df) >= 6:
            val = float(df["Close"].iloc[-1])
            chg5 = (val / float(df["Close"].iloc[-6]) - 1.0) * 100.0
            macro[label] = {"value": round(val, 2), "chg_5d_pct": round(chg5, 2)}

    above20, above50, valid_cnt = 0, 0, 0
    pct_matrix: list[pd.Series] = []
    for sym in universe_tickers:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        valid_cnt += 1
        above20 += 1 if float(last["Close"]) > float(last["EMA20"]) else 0
        above50 += 1 if float(last["Close"]) > float(last["SMA50"]) else 0
        pct_matrix.append(d["Pct1D"].tail(12).rename(sym))

    pct20 = round((above20 / valid_cnt * 100.0) if valid_cnt else 0.0, 1)
    pct50 = round((above50 / valid_cnt * 100.0) if valid_cnt else 0.0, 1)
    up3_last, dn3_last, dn4_last, r5, r10 = 0, 0, 0, 1.0, 1.0
    if pct_matrix:
        pm = pd.concat(pct_matrix, axis=1)
        up3, dn3, dn4 = (pm >= 3.0).sum(axis=1), (pm <= -3.0).sum(axis=1), (pm <= -4.0).sum(axis=1)
        up3_last, dn3_last, dn4_last = int(up3.iloc[-1]), int(dn3.iloc[-1]), int(dn4.iloc[-1])
        r5 = round(float(up3.tail(5).sum()) / max(1.0, float(dn3.tail(5).sum())), 2)
        r10 = round(float(up3.tail(10).sum()) / max(1.0, float(dn3.tail(10).sum())), 2)

    vix_val = macro.get("VIX", {}).get("value", 18.0)
    tnx_val = macro.get("TNX", {}).get("value", 4.2)
    status, label, max_exp = _score_regime(bench_status.get("SPY", {}), bench_status.get("QQQ", {}), pct20, vix_val, r5, dn4_last, valid_cnt)

    spy_df = ohlcv.get("SPY")
    spy_ret20 = float(spy_df["Close"].pct_change(20).iloc[-1] * 100.0) if (spy_df is not None and len(spy_df) > 21) else 0.0
    etfs: list[dict[str, Any]] = []
    for sym, name in sector_etfs.items():
        df = ohlcv.get(sym)
        if df is None or len(df) < 65:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        p5, p20 = float(last["Pct5D"]), float(last["Pct20D"])
        p60 = float(d["Close"].pct_change(60).iloc[-1] * 100.0)
        etfs.append(
            {
                "symbol": sym,
                "name": name,
                "pct1d": round(float(last["Pct1D"]), 2),
                "pct5d": round(p5, 2),
                "pct20d": round(p20, 2),
                "rs20vsSpy": round(p20 - spy_ret20, 2),
                "above20ema": bool(float(last["Close"]) > float(last["EMA20"])),
                "_score": 0.35 * p5 + 0.45 * p20 + 0.20 * p60,
            }
        )
    etfs.sort(key=lambda x: x["_score"], reverse=True)
    for e in etfs:
        e.pop("_score", None)

    as_of = spy_df.index[-1].strftime("%Y-%m-%d") if (spy_df is not None and not spy_df.empty) else ""
    result = {
        "asOf": as_of,
        "regime": {
            "status": status,
            "label": label,
            "maxExposure": max_exp,
            "vix": vix_val,
            "tnx": tnx_val,
            "vixChg5dPct": macro.get("VIX", {}).get("chg_5d_pct", 0.0),
            "tnxChg5dPct": macro.get("TNX", {}).get("chg_5d_pct", 0.0),
            "breadthAbove20Pct": pct20,
            "breadthAbove50Pct": pct50,
            "ratio5d3Pct": r5,
            "ratio10d3Pct": r10,
            "up3Count": up3_last,
            "dn3Count": dn3_last,
        },
        "benchmarks": bench_list,
        "sectorEtfs": etfs[:10],
    }
    if save_cache:
        atomic_write_json(CACHE_DIR / "latest_regime.json", result)
    return result


def build_daily_draft(*, use_cache: bool = True, save: bool = True) -> dict[str, Any]:
    """Build SSOT v1.1 daily review draft JSON with portfolio Free-Roll verdicts and ToS OCO orders."""
    cfg = load_universe_config()
    tickers, _ = load_active_universe()
    moat_map = build_moat_map(cfg)
    themes_cfg = load_themes_config()
    themes_map = build_stock_themes_map(themes_cfg)
    pos_cfg = load_positions_config()
    pos_syms = [str(p["symbol"]).upper() for p in pos_cfg.get("positions", [])]

    all_syms = list(
        dict.fromkeys(
            cfg.get("benchmarks", ["SPY", "QQQ", "IWM"])
            + list((cfg.get("macro") or {"VIX": "^VIX", "TNX": "^TNX"}).values())
            + list((cfg.get("sector_etfs") or {}).keys())
            + tickers
            + pos_syms
        )
    )
    ohlcv = fetch_ohlcv_batch(all_syms, period="1y", interval="1d", use_cache=use_cache, cache_tag="daily1y")
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY benchmark data unavailable.")
    spy_close = spy_df["Close"]

    reg_data = compute_market_regime(ohlcv, save_cache=True)
    as_of = reg_data["asOf"]
    r_status = reg_data["regime"]["status"]

    e_days_map = fetch_earnings_days_map(pos_syms, as_of=as_of, use_cache=use_cache) if pos_syms else {}
    port_eval = evaluate_portfolio(
        pos_cfg, ohlcv, spy_close, regime_status=r_status, earnings_days_map=e_days_map, as_of_date=as_of
    )
    ps = port_eval["summary"]
    blocked_themes = set(ps.get("blockedThemes") or [])

    scan_by_sym: dict[str, dict[str, Any]] = {}
    for sym in tickers:
        df = ohlcv.get(sym)
        if df is None or len(df) < 60:
            continue
        info = detect_setups(df, spy_close, moat_tier=moat_map.get(sym))
        if info:
            info["symbol"] = sym
            info["themes"] = themes_map.get(sym, [])
            scan_by_sym[sym] = info

    theme_rows = compute_theme_resonance(scan_by_sym, themes_cfg)
    strong_themes = {t["theme"] for t in theme_rows if "强共振" in t["status"] or "资金启动" in t["status"]}

    mainlines: list[dict[str, Any]] = []
    fading: list[dict[str, Any]] = []
    for idx, tr in enumerate(theme_rows):
        if "弱势退潮" in tr["status"] and len(fading) < 4:
            fading.append(
                {
                    "theme": tr["theme"],
                    "subStage": "退潮·初退",
                    "above20Pct": tr["above20_pct"],
                    "avg5dPct": tr["avg_5d"],
                    "avg20dPct": tr["avg_20d"],
                    "reason": "资金高低切",
                    "capitalFlowTo": theme_rows[0]["theme"] if theme_rows else "现金防守",
                    "riskHint": "站回 20EMA 之前不抄底。",
                }
            )
        elif (not tr["small_sample"]) and len(mainlines) < 4 and ("强共振" in tr["status"] or "启动" in tr["status"] or idx < 2):
            tier = "T1" if len(mainlines) < 2 else "T2"
            part = "观察" if (r_status == "RED" or not ps["canOpenNew"]) else ("跟踪" if tier == "T1" else "观察")
            mainlines.append(
                {
                    "theme": tr["theme"],
                    "tier": tier,
                    "stage": "发酵" if tr["avg_5d"] > 0 else "分歧",
                    "prevStatus": "—",
                    "currStatus": "延续" if tr["above20_pct"] >= 50 else "高位分化",
                    "resonanceStatus": tr["status"],
                    "upTodayRatio": f"{tr['up_today']}/{tr['count']} ({int(tr['up_ratio_pct'])}%)",
                    "above20Pct": tr["above20_pct"],
                    "avg5dPct": tr["avg_5d"],
                    "avg20dPct": tr["avg_20d"],
                    "leaders": tr["leaders"],
                    "catalyst": "待 Agent 检索核实主线最新催化",
                    "participation": part,
                    "keyValidation": "核心龙头放量守住 10/20EMA",
                    "falsification": "领涨龙头放量跌破 20EMA 且板块上涨比 <30%",
                }
            )

    candidates = [v for v in scan_by_sym.values() if (v.get("adr20") or 0) >= 2.2 and v.get("uptrend")]
    candidates.sort(key=lambda x: x["score"], reverse=True)
    focus_list: list[dict[str, Any]] = []
    for c in candidates[:8]:
        sym = c["symbol"]
        in_strong = any(t in strong_themes for t in c["themes"])
        theme_blocked = bool(c["themes"] and c["themes"][0] in blocked_themes)
        can_track = (r_status != "RED") and ps["canOpenNew"] and in_strong and (not theme_blocked) and c["dist_ema20_atr"] <= 2.0
        tos_ord = build_tos_order_plan(
            symbol=sym,
            close=c["close"],
            adr20_pct=c["adr20"] or 3.0,
            dist_ema20_atr=c["dist_ema20_atr"],
            ema10=c["ema10"],
            ema20=c["ema20"],
            pivot_high=c["pivot_high"],
            stop_price=c["swing_stop"],
            equity=ps["accountEquity"],
            risk_pct=ps["defaultRiskPct"],
            remaining_heat_pct=ps["remainingHeatPct"],
            max_single_pos_pct=ps["maxSinglePosPct"],
            lock_profit_r=ps["lockProfitR"],
            can_open_new=can_track,
        )
        entry_plan = (
            f"已延伸 ({c['dist_ema20_atr']:+.1f}x ATR)，不追高，等回踩 10/20EMA (${tos_ord['entryTrigger']:.2f}) 低吸"
            if c["dist_ema20_atr"] > 2.0
            else f"突破 ${tos_ord['entryTrigger']:.2f} 触发（上限 ${tos_ord['limitCap']:.2f}）"
        )
        focus_list.append(
            {
                "symbol": sym,
                "moatTier": c["moat_tier"] or "EMERGING_MOAT",
                "themes": c["themes"][:2] or ["核心池"],
                "themeResonance": "🔥主线共振" if in_strong else "独立强势",
                "close": c["close"],
                "pct1d": c["pct_1d"],
                "pct5d": c["pct_5d"],
                "adr20Pct": c["adr20"],
                "rvol": c["rvol"],
                "dist20emaAtr": c["dist_ema20_atr"],
                "eventAvwapDiffPct": c["event_avwap_diff"],
                "setups": c["tags"],
                "participation": "跟踪" if can_track else "观察",
                "entryPlan": entry_plan,
                "stopPrice": tos_ord["stopPrice"],
                "stopVsAdr": tos_ord["stopVsAdr"],
                "tosOrder": tos_ord,
                "catalyst": "待 Agent 检索核实财报/消息面催化",
                "riskWarning": "高乖离勿追高" if c["dist_ema20_atr"] > 2.0 else "",
            }
        )

    high_rvol = sorted(scan_by_sym.values(), key=lambda x: x["rvol"], reverse=True)[:6]
    draft = {
        "schemaVersion": "1.1",
        "date": as_of,
        "mode": "closing",
        "subtitle": f"美股护城河高弹性核心池收盘草稿（{reg_data['regime']['label']}）",
        "portfolioSummary": ps,
        "positionActions": port_eval["positions"],
        "regime": reg_data["regime"],
        "benchmarks": reg_data["benchmarks"],
        "sectorEtfs": reg_data["sectorEtfs"],
        "marketFeatures": [
            {
                "label": f"大盘环境：{reg_data['regime']['label']}",
                "body": f"核心池 >20EMA 宽度 {reg_data['regime']['breadthAbove20Pct']}%，VIX {reg_data['regime']['vix']}，5D 涨跌比 {reg_data['regime']['ratio5d3Pct']}。",
                "callout": "success" if r_status == "GREEN" else ("danger" if r_status == "RED" else "warning"),
            },
            {
                "label": "持仓与 Open Heat 风控阀门",
                "body": ps["gateNote"],
                "callout": "info" if ps["canOpenNew"] else "danger",
            },
        ],
        "mainlines": mainlines,
        "fadingThemes": fading,
        "focusList": focus_list,
        "avoidWarnings": [],
        "highRvolWatch": [
            {
                "symbol": x["symbol"],
                "theme": (x["themes"][0] if x["themes"] else "核心池"),
                "close": x["close"],
                "pct1d": x["pct_1d"],
                "gapPct": x["gap_pct"],
                "rvol": x["rvol"],
                "note": "放量异动，待核实催化",
            }
            for x in high_rvol
        ],
        "nextDayPlan": {
            "openingOrder": [p["symbol"] for p in port_eval["positions"]] + [f["symbol"] for f in focus_list[:4]],
            "exposureNote": reg_data["regime"]["maxExposure"],
            "keyTriggers": [ps["gateNote"]],
        },
        "conclusion": {
            "summary": f"{as_of} {reg_data['regime']['label']}，优先执行持仓 Free-Roll 纪律。",
            "diffFromPrevDay": "待 Agent 对照上一交易日补充变化。",
        },
    }
    if save:
        atomic_write_json(DAILY_DIR / f"{as_of}.json", draft)
        export_tos_watchlist([p["symbol"] for p in port_eval["positions"]], [f["symbol"] for f in focus_list])
    return draft
