"""Daily Position Verdict & Open Portfolio Heat State Machine (At-Risk vs Risk-Free Free Roll)."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from tabulate import tabulate

from common import (
    CACHE_DIR,
    DATA_DIR,
    build_moat_map,
    build_stock_themes_map,
    detect_setups,
    fetch_ohlcv_batch,
    load_themes_config,
    load_universe_config,
)

POSITIONS_PATH = DATA_DIR / "positions.json"


def load_positions_config(path: Optional[Path] = None) -> dict:
    p = path or POSITIONS_PATH
    if not p.exists():
        return {
            "updatedAt": datetime.now().strftime("%Y-%m-%d"),
            "accountEquity": 100000.0,
            "defaultRiskPct": 0.85,
            "maxOpenHeatPct": 3.0,
            "maxSinglePosPct": 30.0,
            "lockProfitR": 2.0,
            "positions": [],
        }
    return json.loads(p.read_text(encoding="utf-8"))


def evaluate_portfolio(
    pos_cfg: dict,
    ohlcv: Dict[str, pd.DataFrame],
    spy_close: pd.Series,
    regime_status: str = "YELLOW",
    earnings_days_map: Optional[Dict[str, int]] = None,
    as_of_date: Optional[str] = None,
) -> dict:
    """Evaluate all open positions and compute Open Portfolio Heat & daily action verdicts."""
    equity = float(pos_cfg.get("accountEquity", 100000.0))
    default_risk_pct = float(pos_cfg.get("defaultRiskPct", 0.85))
    max_heat_pct = float(pos_cfg.get("maxOpenHeatPct", 3.0))
    max_single_pct = float(pos_cfg.get("maxSinglePosPct", 30.0))
    lock_r = float(pos_cfg.get("lockProfitR", 2.0))
    raw_positions = pos_cfg.get("positions", [])

    u_cfg = load_universe_config()
    moat_map = build_moat_map(u_cfg)
    themes_map = build_stock_themes_map(load_themes_config())
    earnings_days_map = earnings_days_map or {}

    as_of_ts = pd.Timestamp(as_of_date) if as_of_date else (spy_close.index[-1] if not spy_close.empty else pd.Timestamp.now())

    evaluated: List[dict] = []
    total_mkt_val = 0.0
    total_open_risk = 0.0
    risk_free_cnt = 0
    at_risk_cnt = 0
    held_themes: List[str] = []

    for item in raw_positions:
        sym = str(item["symbol"]).upper().strip()
        shares = int(float(item["shares"]))
        if shares <= 0:
            continue
        entry = float(item["entryPrice"])
        stop = float(item["stopPrice"])
        init_stop = float(item.get("initialStop") or (stop if stop < entry else round(entry * 0.965, 2)))
        entry_date_str = item.get("entryDate")

        df = ohlcv.get(sym)
        info = detect_setups(df, spy_close, moat_tier=moat_map.get(sym)) if (df is not None and len(df) >= 60) else {}
        close = float(info.get("close") or (df["Close"].iloc[-1] if df is not None and not df.empty else entry))
        ema10 = float(info.get("ema10") or close)
        ema20 = float(info.get("ema20") or close)
        ema21 = float(info.get("ema21") or close)
        adr20 = float(info.get("adr20") or 3.0)
        rvol = float(info.get("rvol") or 1.0)
        pct1d = float(info.get("pct_1d") or 0.0)
        dist_atr = float(info.get("dist_ema20_atr") or 0.0)

        is_risk_free = stop >= entry
        if is_risk_free:
            risk_free_cnt += 1
            open_risk_dollars = 0.0
        else:
            at_risk_cnt += 1
            open_risk_dollars = max(0.0, (entry - stop) * shares)

        unit_risk = abs(entry - init_stop) if abs(entry - init_stop) > 1e-6 else entry * (adr20 / 100.0)
        unrealized_pnl = (close - entry) * shares
        unrealized_pct = (close / entry - 1.0) * 100.0 if entry > 0 else 0.0
        unrealized_r = (close - entry) / unit_risk if unit_risk > 0 else 0.0
        lock_target_price = round(entry + lock_r * unit_risk, 2)

        mkt_val = close * shares
        weight_pct = (mkt_val / equity * 100.0) if equity > 0 else 0.0
        total_mkt_val += mkt_val
        total_open_risk += open_risk_dollars

        days_held = 0
        if entry_date_str and df is not None and not df.empty:
            days_held = int((df.index > pd.Timestamp(entry_date_str)).sum())

        sym_themes = themes_map.get(sym, [])
        held_themes.extend(sym_themes)
        days_to_earn = earnings_days_map.get(sym)

        # Decision state machine
        sell_half = max(1, shares // 2)
        rem_shares = max(0, shares - sell_half)

        if close <= stop or (not is_risk_free and close < ema20 * 0.985 and rvol >= 1.8 and pct1d <= -2.0):
            v_code = "SELL_STOP_BROKEN"
            v_label = "🔴 破位/触及止损·立即卖出"
            tos_cmd = f"SELL -{shares} {sym} MKT"
            reason = f"收盘 ${close:.2f} 跌破风控线 (${stop:.2f}) 或放量破 20EMA，无条件执行止损保护本金。"
        elif days_to_earn is not None and 0 <= days_to_earn <= 5 and unrealized_pct < 8.0:
            v_code = "EARNINGS_PROTECT"
            v_label = "🟠 临近财报垫子不足·减仓避雷"
            exit_qty = shares if not is_risk_free else sell_half
            tos_cmd = f"SELL -{exit_qty} {sym} @{close:.2f} LMT DAY"
            reason = f"距财报仅 {days_to_earn} 天且浮盈 {unrealized_pct:+.1f}% (<8%安全垫)，严禁裸赌财报跳空。"
        elif (not is_risk_free) and unrealized_r >= lock_r:
            v_code = "LOCK_AND_FREE_ROLL"
            v_label = "🎯 达标减半锁利 + 移至保本(解锁无风险!)"
            if rem_shares > 0:
                tos_cmd = f"SELL -{sell_half} {sym} @{close:.2f} LMT DAY  |  改止损: SELL -{rem_shares} {sym} @{entry:.2f} STP GTC"
            else:
                tos_cmd = f"SELL -{shares} {sym} @{close:.2f} LMT DAY"
            reason = f"浮盈已达 {unrealized_r:+.2f}R (≥+{lock_r:.1f}R)！立即兑现一半利润并将余仓止损推上成本价 ${entry:.2f}，进入零风险顺势持仓。"
        elif (not is_risk_free) and days_held >= 5 and unrealized_r < 0.5:
            v_code = "TIME_STOP_WARN"
            v_label = "🟡 持仓滞涨·收紧止损/择机换强"
            tight_stop = round(max(stop, min(close * 0.985, float(df["Low"].tail(3).min()) if df is not None else stop)), 2)
            tos_cmd = f"SELL -{shares} {sym} @{tight_stop:.2f} STP GTC"
            reason = f"有风险状态已持仓 {days_held} 个交易日仍未脱离成本区 ({unrealized_r:+.2f}R)，极端行情下宜收紧止损至 ${tight_stop:.2f}。"
        elif is_risk_free and close < ema21 * 0.992 and pct1d < -0.8:
            v_code = "TRAIL_EXIT"
            v_label = "🟠 无风险底仓破21EMA·止盈结账"
            tos_cmd = f"SELL -{shares} {sym} @{close:.2f} LMT DAY"
            reason = f"无风险底仓收盘 (${close:.2f}) 有效跌破 21EMA (${ema21:.2f})，按均线冲浪纪律止盈落袋。"
        elif is_risk_free:
            v_code = "HOLD_RISK_FREE"
            v_label = "🟢 无风险底仓·安心继续持仓"
            trail_ref = round(max(stop, ema21 * 0.99 if dist_atr < 2.8 else ema10 * 0.99), 2)
            tos_cmd = f"维持保本/移动止损: SELL -{shares} {sym} @{trail_ref:.2f} STP GTC"
            reason = f"本金风险已归零 (止损 ${stop:.2f} ≥ 成本 ${entry:.2f})，站稳 21EMA (${ema21:.2f})，忽略盘中洗盘继续让利润奔跑。"
        else:
            v_code = "HOLD_AT_RISK"
            v_label = "🔵 有风险观察·严守止损等推保本"
            tos_cmd = f"核对ToS止损挂单: SELL -{shares} {sym} @{stop:.2f} STP GTC (达 ${lock_target_price:.2f} 减半推保本)"
            reason = f"当前浮盈 {unrealized_r:+.2f}R，距离 +{lock_r:.1f}R 解锁无风险目标价 ${lock_target_price:.2f} 差 {(lock_target_price / close - 1) * 100:+.1f}%。"

        evaluated.append(
            {
                "symbol": sym,
                "themes": sym_themes[:2],
                "shares": shares,
                "entryPrice": round(entry, 2),
                "stopPrice": round(stop, 2),
                "close": round(close, 2),
                "pct1d": round(pct1d, 2),
                "unrealizedPct": round(unrealized_pct, 2),
                "unrealizedPnl": round(unrealized_pnl, 2),
                "unrealizedR": round(unrealized_r, 2),
                "riskState": "RISK_FREE" if is_risk_free else "AT_RISK",
                "openRiskDollars": round(open_risk_dollars, 2),
                "openRiskPct": round(open_risk_dollars / equity * 100.0, 2) if equity > 0 else 0.0,
                "weightPct": round(weight_pct, 1),
                "lockTargetPrice": lock_target_price,
                "verdictCode": v_code,
                "verdictLabel": v_label,
                "reason": reason,
                "tosOrder": tos_cmd,
            }
        )

    open_heat_pct = round((total_open_risk / equity * 100.0) if equity > 0 else 0.0, 2)
    rem_heat_pct = round(max(0.0, max_heat_pct - open_heat_pct), 2)
    exposure_pct = round((total_mkt_val / equity * 100.0) if equity > 0 else 0.0, 1)
    can_open_new = (regime_status != "RED") and (rem_heat_pct >= 0.35)

    if regime_status == "RED":
        gate_note = "🔴 大盘红灯防守期：禁止新开多头有风险仓位，仅管理现有持仓或空仓观望。"
    elif not can_open_new:
        gate_note = f"⛔ 账户未推保本总在险敞口已达 {open_heat_pct:.2f}% (上限 {max_heat_pct:.1f}%)：必须等老仓推至保本解锁无风险后，才允许开新仓！"
    else:
        eff_risk = round(min(default_risk_pct, rem_heat_pct), 2)
        gate_note = f"✅ 剩余可用在险预算 {rem_heat_pct:.2f}%（建议下笔单风险 {eff_risk:.2f}%，单票上限 {max_single_pct:.0f}%）。"

    return {
        "asOf": as_of_ts.strftime("%Y-%m-%d"),
        "summary": {
            "accountEquity": round(equity, 2),
            "defaultRiskPct": default_risk_pct,
            "maxOpenHeatPct": max_heat_pct,
            "maxSinglePosPct": max_single_pct,
            "lockProfitR": lock_r,
            "positionCount": len(evaluated),
            "riskFreeCount": risk_free_cnt,
            "atRiskCount": at_risk_cnt,
            "totalExposurePct": exposure_pct,
            "openRiskDollars": round(total_open_risk, 2),
            "openHeatPct": open_heat_pct,
            "remainingHeatPct": rem_heat_pct,
            "canOpenNew": can_open_new,
            "gateNote": gate_note,
            "heldThemes": sorted(set(held_themes)),
        },
        "positions": evaluated,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate open positions (At-Risk vs Risk-Free Free Roll) & Open Heat.")
    parser.add_argument("--file", default=str(POSITIONS_PATH), help="Path to positions.json")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh market data download")
    args = parser.parse_args()

    pos_cfg = load_positions_config(Path(args.file))
    regime_status = "YELLOW"
    reg_cache = CACHE_DIR / "latest_regime.json"
    if reg_cache.exists():
        raw_r = str(json.loads(reg_cache.read_text(encoding="utf-8")).get("regime", "YELLOW"))
        regime_status = "GREEN" if raw_r.startswith("GREEN") else ("RED" if raw_r.startswith("RED") else "YELLOW")

    pos_syms = [str(x["symbol"]).upper() for x in pos_cfg.get("positions", [])]
    ohlcv = fetch_ohlcv_batch(["SPY"] + pos_syms, period="1y", interval="1d", use_cache=not args.no_cache, cache_tag="daily1y")
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY benchmark data unavailable.")

    report = evaluate_portfolio(pos_cfg, ohlcv, spy_df["Close"], regime_status=regime_status)
    s = report["summary"]

    print(f"## 账户风险预算与持仓每日裁决 ({report['asOf']} | 大盘: {regime_status})\n")
    print(f"- **账户净值**: `${s['accountEquity']:,.0f}` | **当前总仓位**: `{s['totalExposurePct']:.1f}%` ({s['positionCount']} 只: 🟢无风险 {s['riskFreeCount']} / 🔴有风险 {s['atRiskCount']})")
    print(f"- **未推保本总在险敞口 (Open Heat)**: `{s['openHeatPct']:.2f}%` / 上限 `{s['maxOpenHeatPct']:.1f}%` (`${s['openRiskDollars']:,.0f}`)")
    print(f"- **新开仓权限阀门**: {s['gateNote']}\n")

    if not report["positions"]:
        print("当前空仓（`data/positions.json` 无持仓记录），100% 现金无风险状态。")
        return

    rows = [
        [
            p["symbol"],
            "🟢无风险" if p["riskState"] == "RISK_FREE" else "🔴有风险",
            p["shares"],
            f"${p['entryPrice']:.2f}",
            f"${p['stopPrice']:.2f}",
            f"${p['close']:.2f} ({p['pct1d']:+.2f}%)",
            f"{p['unrealizedR']:+.2f}R ({p['unrealizedPct']:+.1f}%)",
            f"{p['openRiskPct']:.2f}%",
            p["verdictLabel"],
            p["tosOrder"],
        ]
        for p in report["positions"]
    ]
    print(
        tabulate(
            rows,
            headers=["代码", "状态", "股数", "成本价", "当前止损", "现价(1D)", "浮动R(盈亏%)", "在险%", "今日去留裁决", "ToS 执行/核对指令"],
            tablefmt="github",
        )
    )


if __name__ == "__main__":
    main()
