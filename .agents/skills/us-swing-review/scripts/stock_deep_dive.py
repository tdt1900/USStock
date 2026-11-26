"""Deep-dive swing diagnosis, 65m structure, moat check, Free-Roll status, and thinkorswim OCO sizing for one ticker."""

from __future__ import annotations

import argparse
from datetime import datetime

import numpy as np
import pandas as pd
import yfinance as yf
from tabulate import tabulate

from common import (
    CACHE_DIR,
    build_moat_map,
    build_sector_map,
    build_stock_themes_map,
    detect_setups,
    fetch_ohlcv_batch,
    load_themes_config,
    load_universe_config,
)
from position_manager import evaluate_portfolio, load_positions_config
from tos_helper import build_tos_order_plan


def fetch_65m_summary(symbol: str) -> str:
    """Build true 65-minute bars (6 bars per 390-min US session) from 5-minute intraday data."""
    try:
        df5 = yf.download(symbol, period="15d", interval="5m", auto_adjust=True, progress=False)
        if df5 is None or df5.empty:
            return "暂无法获取日内 5m 数据以合成 65 分钟 K 线（离线环境使用日线结构）。"
        if isinstance(df5.columns, pd.MultiIndex):
            df5.columns = [c[0] for c in df5.columns]
        if df5.index.tz is not None:
            df5 = df5.tz_convert("America/New_York")
        df5 = df5.between_time("09:30", "15:59")
        if df5.empty:
            return "无常规交易时段日内数据。"

        bars = []
        for day, grp in df5.groupby(df5.index.date):
            start_ts = pd.Timestamp(f"{day} 09:30:00", tz=grp.index.tz)
            mins = ((grp.index - start_ts).total_seconds() // 60).astype(int)
            bucket = np.clip(mins // 65, 0, 5)
            for _, b_grp in grp.groupby(bucket):
                bars.append(
                    {
                        "dt": b_grp.index[-1],
                        "Open": float(b_grp["Open"].iloc[0]),
                        "High": float(b_grp["High"].max()),
                        "Low": float(b_grp["Low"].min()),
                        "Close": float(b_grp["Close"].iloc[-1]),
                        "Volume": float(b_grp["Volume"].sum()),
                    }
                )
        df65 = pd.DataFrame(bars).set_index("dt")
        if len(df65) < 25:
            return "65 分钟 K 线数量不足。"
        ema10 = df65["Close"].ewm(span=10, adjust=False).mean().iloc[-1]
        ema20 = df65["Close"].ewm(span=20, adjust=False).mean().iloc[-1]
        last_c = float(df65["Close"].iloc[-1])
        last_6 = df65.tail(6)
        day_hi = float(last_6["High"].max())
        day_lo = float(last_6["Low"].min())
        struct = (
            "65m 多头排列（价格 > 10EMA > 20EMA）"
            if (last_c > ema10 > ema20)
            else ("65m 均线缠绕/回踩测试" if last_c >= ema20 * 0.995 else "65m 跌破 20EMA 偏弱")
        )
        return (
            f"{struct} | 现价 {last_c:.2f} | 65m-10EMA={ema10:.2f}, 65m-20EMA={ema20:.2f} | "
            f"近1交易日区间 [{day_lo:.2f}, {day_hi:.2f}]"
        )
    except Exception as e:
        return f"65分钟结构计算跳过 ({e})"


def fetch_next_earnings(symbol: str) -> str:
    try:
        t = yf.Ticker(symbol)
        cal = t.calendar
        if isinstance(cal, dict) and "Earnings Date" in cal:
            dates = cal["Earnings Date"]
            if isinstance(dates, list) and dates:
                d0 = dates[0]
                d_str = d0.strftime("%Y-%m-%d") if hasattr(d0, "strftime") else str(d0)
                days = (pd.Timestamp(d_str) - pd.Timestamp(datetime.now().strftime("%Y-%m-%d"))).days
                if days < 0:
                    return f"{d_str} (最近一次财报，已过 {abs(days)} 天)"
                warn = " ⚠️(临近财报 ≤7天，无 ≥8% 安全垫严禁裸赌!)" if 0 <= days <= 7 else ""
                return f"{d_str} (距今约 {days} 天){warn}"
    except Exception:
        pass
    return "未获取到明确日期（请用 search_web 核查）"


def estimate_price_cycle(info: dict) -> str:
    if info["dist_ema20_atr"] >= 2.5:
        return "Exhaustion Extension (力竭延伸 · 严禁追高，持仓宜分批锁利)"
    if "WedgePop" in info["tags"]:
        return "Wedge Pop (楔形弹出 · 回调后放量右侧转折窗口)"
    if "EMACrossback" in info["tags"]:
        return "EMA Crossback (多头均线缩量回踩 · 低风险上车窗口)"
    if "VCP紧缩" in info["tags"]:
        return "Base & Tight Contraction (收敛蓄势 · 等待突破颈线触发)"
    if info["uptrend"]:
        return "Stage 2 上升趋势延续期"
    if not info["above_20ema"] and info["above_50sma"]:
        return "回踩中期均线消化期（观察止跌企稳，勿急抄底）"
    return "弱势破位/筑底阶段（Wedge Drop · 暂不做多）"


def main() -> None:
    parser = argparse.ArgumentParser(description="Deep-dive swing diagnosis & thinkorswim order plan for a US stock.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol, e.g., SPOT or NVDA")
    parser.add_argument("--equity", type=float, default=None, help="Override account equity in USD (default from positions.json)")
    parser.add_argument("--risk", type=float, default=None, help="Override risk fraction (e.g. 0.0085 = 0.85%)")
    parser.add_argument("--entry", type=float, default=None, help="Planned entry price")
    parser.add_argument("--stop", type=float, default=None, help="Planned stop price")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh data download")
    args = parser.parse_args()

    sym = args.symbol.upper().strip()
    cfg = load_universe_config()
    sector_map = build_sector_map(cfg)
    moat_map = build_moat_map(cfg)
    themes_cfg = load_themes_config()
    stock_themes_map = build_stock_themes_map(themes_cfg)

    pos_cfg = load_positions_config()
    if args.equity is not None:
        pos_cfg["accountEquity"] = args.equity
    if args.risk is not None:
        pos_cfg["defaultRiskPct"] = args.risk * 100.0 if args.risk < 0.1 else args.risk

    regime_status = "YELLOW"
    reg_cache = CACHE_DIR / "latest_regime.json"
    if reg_cache.exists():
        raw_r = str(pd.io.json.loads(reg_cache.read_text(encoding="utf-8")).get("regime", "YELLOW")) if hasattr(pd.io.json, "loads") else ""
        if not raw_r:
            import json as _json
            raw_r = str(_json.loads(reg_cache.read_text(encoding="utf-8")).get("regime", "YELLOW"))
        regime_status = "GREEN" if raw_r.startswith("GREEN") else ("RED" if raw_r.startswith("RED") else "YELLOW")

    sector = sector_map.get(sym, "池外标的")
    moat_tier = moat_map.get(sym)
    moat_str = (
        "🏰 CORE_MOAT (宽护城河行业龙头)"
        if moat_tier == "CORE_MOAT"
        else ("🚀 EMERGING_MOAT (高壁垒成长新贵)" if moat_tier == "EMERGING_MOAT" else "⚠️ 非核心护城河池标的（注意基本面质量核验）")
    )
    sym_themes = stock_themes_map.get(sym, [])
    theme_peers = []
    for th in sym_themes:
        for p in themes_cfg.get(th, []):
            if p != sym and p not in theme_peers:
                theme_peers.append(p)
    peers = theme_peers[:8] if theme_peers else [p for p in cfg.get("candidate_groups", {}).get(sector, []) if p != sym][:8]
    peer_label = " / ".join(sym_themes) if sym_themes else sector

    held_syms = [str(p["symbol"]).upper() for p in pos_cfg.get("positions", [])]
    ohlcv = fetch_ohlcv_batch(
        ["SPY", sym] + peers + held_syms,
        period="1y",
        interval="1d",
        use_cache=not args.no_cache,
        cache_tag="daily1y",
    )
    if sym not in ohlcv or "SPY" not in ohlcv:
        raise RuntimeError(f"Could not fetch data for {sym} or SPY.")

    df = ohlcv[sym]
    spy_close = ohlcv["SPY"]["Close"]
    info = detect_setups(df, spy_close, moat_tier=moat_tier)
    as_of = df.index[-1].strftime("%Y-%m-%d")

    port_eval = evaluate_portfolio(pos_cfg, ohlcv, spy_close, regime_status=regime_status, as_of_date=as_of)
    port_sum = port_eval["summary"]
    existing_pos = next((p for p in port_eval["positions"] if p["symbol"] == sym), None)

    min_adr_rule = float(cfg.get("screening_rules", {}).get("min_adr_pct", 2.2))
    adr_ok = (info["adr20"] or 0.0) >= min_adr_rule

    print(f"## {sym} ({sector}) 波段深度诊断 & ToS 执行方案 ({as_of})\n")
    print(f"- **护城河定位**: {moat_str}")
    print(f"- **所属题材/主线**: {', '.join(sym_themes) if sym_themes else '未归类题材'}")
    print(f"- **大盘环境 & 账户在险阀门**: `{regime_status}` | Open Heat `{port_sum['openHeatPct']:.2f}% / {port_sum['maxOpenHeatPct']:.1f}%`")
    print(f"- **价格周期定位 (Oliver Kell)**: {estimate_price_cycle(info)}")
    print(f"- **65分钟日内结构**: {fetch_65m_summary(sym)}")
    print(f"- **下次财报日期**: {fetch_next_earnings(sym)}")
    print(f"- **触发形态标签**: {', '.join(info['tags']) if info['tags'] else '无显著买点信号'} (综合评分: {info['score']})")

    if existing_pos:
        print(f"\n### 0. 📌 当前已持仓去留裁决（优先管理手上的仓位）")
        p_rows = [
            ["风险状态", "🟢 无风险底仓 (Free Roll)" if existing_pos["riskState"] == "RISK_FREE" else "🔴 有风险仓位 (At-Risk)"],
            ["持仓股数 / 成本 / 现止损", f"{existing_pos['shares']} 股 | 成本 ${existing_pos['entryPrice']:.2f} | 止损 ${existing_pos['stopPrice']:.2f}"],
            ["当前浮盈 / R 倍数", f"${existing_pos['unrealizedPnl']:+,.0f} ({existing_pos['unrealizedPct']:+.2f}% | {existing_pos['unrealizedR']:+.2f}R)"],
            ["今日裁决", f"**{existing_pos['verdictLabel']}** — {existing_pos['reason']}"],
            ["ToS 改单/平仓指令", f"`{existing_pos['tosOrder']}`"],
        ]
        print(tabulate(p_rows, headers=["持仓维度", "裁决详情"], tablefmt="github"))

    print("\n### 1. 日线核心量价、弹性与抗跌结构")
    adr_note = "✅ 达标高弹性" if adr_ok else f"⚠️ 低于 {min_adr_rule}% 弹性门槛"
    tech_rows = [
        ["现价 / 1日 / 5日 / 20日", f"${info['close']} | {info['pct_1d']:+.2f}% | {info['pct_5d']:+.2f}% | {info['pct_20d']:+.2f}%"],
        ["20日均成交额 / RVOL", f"${info['dollar_vol20_m']:,.1f}M | {info['rvol']:.2f}x"],
        ["ADR20% / ATR14 / 紧缩比", f"{info['adr20']}% ({adr_note}) | ${info['atr14']} | 紧缩比 {info['tightness_ratio']}"],
        ["关键均线 (10E / 20E / 21E)", f"{info['ema10']} / {info['ema20']} / {info['ema21']}"],
        ["趋势均线 (10S / 20S / 50S / 200S)", f"{info['sma10']} / {info['sma20']} / {info['sma50']} / {info['sma200']}"],
        ["距 20EMA 乖离 (ATR 倍数)", f"{info['dist_ema20_atr']:+.2f}x ATR（>2.0x 严禁追高，自动切换回踩限价单）"],
        ["20D 超额 RS / 下跌日抗跌 Alpha", f"{info['rs_pct_20d']:+.2f}% | 大盘下跌日日均超额 {info['downside_alpha']:+.2f}%"],
    ]
    print(tabulate(tech_rows, headers=["维度", "数值"], tablefmt="github"))

    print("\n### 2. 机构成本锚点（Brian Shannon AVWAP）")
    avwap_rows = [
        [k, v["date"], f"${v['avwap']:.2f}", f"{v['diff_pct']:+.2f}%"]
        for k, v in info.get("avwaps", {}).items()
    ]
    print(tabulate(avwap_rows, headers=["锚点类型", "锚定日期", "AVWAP 价格", "现价偏离%"], tablefmt="github"))

    tos_plan = build_tos_order_plan(
        symbol=sym,
        close=args.entry or info["close"],
        adr20_pct=info["adr20"] or 3.0,
        dist_ema20_atr=0.5 if args.entry else info["dist_ema20_atr"],
        ema10=info["ema10"],
        ema20=info["ema20"],
        pivot_high=args.entry or info["pivot_high"],
        stop_price=args.stop or info["swing_stop"],
        equity=port_sum["accountEquity"],
        risk_pct=port_sum["defaultRiskPct"],
        remaining_heat_pct=port_sum["remainingHeatPct"],
        max_single_pos_pct=port_sum["maxSinglePosPct"],
        lock_profit_r=port_sum["lockProfitR"],
        can_open_new=True if args.entry is not None else port_sum["canOpenNew"],
    )

    print(
        f"\n### 3. thinkorswim 条件单与解锁无风险方案 "
        f"（净值 ${port_sum['accountEquity']:,.0f} | 单笔风险 {port_sum['defaultRiskPct']:.2f}% | 单票上限 {port_sum['maxSinglePosPct']:.0f}%）"
    )
    plan_rows = [
        ["挂单模式 / 准入状态", f"`{tos_plan['orderMode']}` | {port_sum['gateNote']}"],
        ["触发价 / 防滑点上限 / 止损", f"触发 ${tos_plan['entryTrigger']:.2f} (上限 ${tos_plan['limitCap']:.2f}) | 硬止损 ${tos_plan['stopPrice']:.2f} ({tos_plan['stopVsAdr']})"],
        ["建议股数 / 仓位占比 / 在险", f"{tos_plan['shares']} 股 | 占总资金 {tos_plan['positionPct']:.1f}% | 实际在险 {tos_plan['riskPct']:.2f}%"],
        ["ToS 主单剪贴板 (Paste Order)", f"`{tos_plan['primaryClipboard']}`"],
        ["1st Triggers OCO 止损腿", f"`{tos_plan['ocoStopLeg'] or '—'}`"],
        ["1st Triggers OCO 推保本锁利腿", f"`{tos_plan['ocoLockLeg'] or '—'}`"],
        ["解锁无风险 (Free Roll) 纪律", tos_plan["freeRollNote"]],
    ]
    print(tabulate(plan_rows, headers=["ToS 执行项", "精确参数与粘贴指令"], tablefmt="github"))

    if peers:
        print(f"\n### 4. 同题材核心股联动对比（{peer_label}）")
        peer_rows = []
        for p in [sym] + peers:
            pdf = ohlcv.get(p)
            if pdf is None or len(pdf) < 60:
                continue
            pinfo = detect_setups(pdf, spy_close, moat_tier=moat_map.get(p))
            peer_rows.append(
                [
                    f"**{p}**" if p == sym else p,
                    "🏰" if moat_map.get(p) == "CORE_MOAT" else "🚀",
                    f"${pinfo['close']:.2f}",
                    f"{pinfo['pct_1d']:+.2f}%",
                    f"{pinfo['pct_5d']:+.2f}%",
                    f"{pinfo['adr20']}%",
                    f"{pinfo['rvol']:.2f}x",
                    "是" if pinfo["above_20ema"] else "否",
                    ", ".join(pinfo["tags"]) if pinfo["tags"] else "-",
                ]
            )
        print(
            tabulate(
                peer_rows,
                headers=["代码", "壁垒", "现价", "1日", "5日", "ADR20", "RVOL", "站上20EMA", "信号"],
                tablefmt="github",
            )
        )


if __name__ == "__main__":
    main()
