"""Daily Position Verdict & Open Portfolio Heat State Machine (At-Risk vs Risk-Free Free Roll)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from usstock.core.io import DATA_DIR, atomic_write_json, file_lock, read_json
from usstock.domain.strategies import DEFAULT_STRATEGY_ID, evaluate_burst_exit, get_strategy_profile
from usstock.domain.universe import build_moat_map, build_stock_themes_map, load_themes_config, load_universe_config
from usstock.market.calendar import ny_today_str
from usstock.market.indicators import detect_setups

POSITIONS_PATH = DATA_DIR / "positions.json"


def default_positions_config() -> dict[str, Any]:
    prof = get_strategy_profile(DEFAULT_STRATEGY_ID)
    return {
        "updatedAt": ny_today_str(),
        "strategyProfile": prof["id"],
        "accountEquity": 100000.0,
        "defaultRiskPct": prof["defaultRiskPct"],
        "maxOpenHeatPct": prof["maxOpenHeatPct"],
        "maxThemeHeatPct": prof["maxThemeHeatPct"],
        "maxSinglePosPct": prof["maxSinglePosPct"],
        "lockProfitR": prof["lockProfitR"],
        "positions": [],
    }


def load_positions_config(path: Path | None = None) -> dict[str, Any]:
    return read_json(path or POSITIONS_PATH, default=None) or default_positions_config()


def save_positions_config(cfg: dict[str, Any], path: Path | None = None) -> Path:
    target = path or POSITIONS_PATH
    with file_lock(target.with_suffix(".lock")):
        return atomic_write_json(target, cfg)


def mutate_positions_config(mutator: Callable[[dict[str, Any]], Any], path: Path | None = None) -> Any:
    """Atomically load, mutate, and save positions.json under an exclusive file lock."""
    target = path or POSITIONS_PATH
    with file_lock(target.with_suffix(".lock")):
        cfg = read_json(target, default=None) or default_positions_config()
        res = mutator(cfg)
        atomic_write_json(target, cfg)
        return res


def _fmt_qty(shares: float) -> str:
    return str(int(round(shares))) if abs(shares - round(shares)) < 1e-4 else f"{round(shares, 4):g}"


def _decide_action(
    *,
    sym: str,
    shares: float,
    entry: float,
    stop: float,
    close: float,
    pct1d: float,
    ema10: float,
    ema20: float,
    ema21: float,
    rvol: float,
    dist_atr: float,
    is_risk_free: bool,
    unrealized_r: float,
    unrealized_pct: float,
    lock_r: float,
    lock_target: float,
    days_held: int,
    days_to_earn: int | None,
    low3: float,
) -> tuple[str, str, str, str]:
    sell_half = max(1, int(shares) // 2) if shares >= 2 else round(shares / 2.0, 4)
    rem_shares = max(0.0, round(shares - sell_half, 4))
    q_all, q_half, q_rem = _fmt_qty(shares), _fmt_qty(sell_half), _fmt_qty(rem_shares)

    if close <= stop or (not is_risk_free and close < ema20 * 0.985 and rvol >= 1.8 and pct1d <= -2.0):
        return (
            "SELL_STOP_BROKEN",
            "🔴 破位/触及止损·立即卖出",
            f"SELL -{q_all} {sym} MKT",
            f"收盘 ${close:.2f} 跌破风控线 (${stop:.2f}) 或放量破 20EMA，无条件执行止损保护本金。",
        )
    if days_to_earn is not None and 0 <= days_to_earn <= 5 and unrealized_pct < 8.0:
        exit_qty = q_all if not is_risk_free else q_half
        return (
            "EARNINGS_PROTECT",
            "🟠 临近财报垫子不足·减仓避雷",
            f"SELL -{exit_qty} {sym} @{close:.2f} LMT DAY",
            f"距财报仅 {days_to_earn} 天且浮盈 {unrealized_pct:+.1f}% (<8%安全垫)，严禁裸赌财报跳空。",
        )
    if (not is_risk_free) and unrealized_r >= lock_r:
        cmd = (
            f"SELL -{q_half} {sym} @{close:.2f} LMT DAY  |  改止损: SELL -{q_rem} {sym} @{entry:.2f} STP GTC"
            if rem_shares > 0
            else f"SELL -{q_all} {sym} @{close:.2f} LMT DAY"
        )
        return (
            "LOCK_AND_FREE_ROLL",
            "🎯 达标减半锁利 + 移至保本(解锁无风险!)",
            cmd,
            f"浮盈已达 {unrealized_r:+.2f}R (≥+{lock_r:.1f}R)！立即兑现一半利润并将余仓止损推上成本价 ${entry:.2f}，进入零风险顺势持仓。",
        )
    if (not is_risk_free) and days_held >= 5 and unrealized_r < 0.5:
        tight_stop = round(max(stop, min(close * 0.985, low3)), 2)
        return (
            "TIME_STOP_WARN",
            "🟡 持仓滞涨·收紧止损/择机换强",
            f"SELL -{q_all} {sym} @{tight_stop:.2f} STP GTC",
            f"有风险状态已持仓 {days_held} 个交易日仍未脱离成本区 ({unrealized_r:+.2f}R)，宜收紧止损至 ${tight_stop:.2f}。",
        )
    if is_risk_free and close < ema21 * 0.992 and pct1d < -0.8:
        return (
            "TRAIL_EXIT",
            "🟠 无风险底仓破21EMA·止盈结账",
            f"SELL -{q_all} {sym} @{close:.2f} LMT DAY",
            f"无风险底仓收盘 (${close:.2f}) 有效跌破 21EMA (${ema21:.2f})，按均线冲浪纪律止盈落袋。",
        )
    if is_risk_free:
        trail_ref = round(max(stop, ema21 * 0.99 if dist_atr < 2.8 else ema10 * 0.99), 2)
        return (
            "HOLD_RISK_FREE",
            "🟢 无风险底仓·安心继续持仓",
            f"SELL -{q_all} {sym} @{trail_ref:.2f} STP GTC",
            f"本金风险已归零 (止损 ${stop:.2f} ≥ 成本 ${entry:.2f})，站稳 21EMA (${ema21:.2f})，继续让利润奔跑。",
        )
    return (
        "HOLD_AT_RISK",
        "🔵 有风险观察·严守止损等推保本",
        f"SELL -{q_all} {sym} @{stop:.2f} STP GTC",
        f"当前浮盈 {unrealized_r:+.2f}R，距离 +{lock_r:.1f}R 解锁无风险目标价 ${lock_target:.2f} 差 {(lock_target / close - 1) * 100:+.1f}%。",
    )


def evaluate_portfolio(
    pos_cfg: dict[str, Any],
    ohlcv: dict[str, pd.DataFrame],
    spy_close: pd.Series,
    regime_status: str = "YELLOW",
    earnings_days_map: dict[str, int] | None = None,
    as_of_date: str | None = None,
) -> dict[str, Any]:
    """Evaluate all open positions and compute Open Portfolio Heat & daily Free-Roll action verdicts."""
    equity = float(pos_cfg.get("accountEquity", 100000.0))
    default_risk_pct = float(pos_cfg.get("defaultRiskPct", 0.85))
    max_heat_pct = float(pos_cfg.get("maxOpenHeatPct", 3.0))
    max_theme_heat_pct = float(pos_cfg.get("maxThemeHeatPct", 1.5))
    max_single_pct = float(pos_cfg.get("maxSinglePosPct", 30.0))
    lock_r = float(pos_cfg.get("lockProfitR", 2.0))

    moat_map = build_moat_map(load_universe_config())
    themes_map = build_stock_themes_map(load_themes_config())
    earnings_map = earnings_days_map or {}
    as_of_ts = pd.Timestamp(as_of_date) if as_of_date else (spy_close.index[-1] if not spy_close.empty else pd.Timestamp.now())

    evaluated: list[dict[str, Any]] = []
    total_mkt_val, total_open_risk = 0.0, 0.0
    risk_free_cnt, at_risk_cnt = 0, 0
    held_themes: list[str] = []
    theme_risk_dollars: dict[str, float] = {}

    for item in pos_cfg.get("positions", []):
        sym = str(item["symbol"]).upper().strip()
        raw_shares = float(item["shares"])
        if raw_shares <= 0:
            continue
        shares: int | float = int(round(raw_shares)) if abs(raw_shares - round(raw_shares)) < 1e-4 else round(raw_shares, 4)
        entry = float(item["entryPrice"])
        stop = float(item["stopPrice"])
        init_stop = float(item.get("initialStop") or (stop if stop < entry else round(entry * 0.965, 2)))

        df = ohlcv.get(sym)
        info = detect_setups(df, spy_close, moat_tier=moat_map.get(sym)) if (df is not None and len(df) >= 60) else {}
        close = float(info.get("close") or (df["Close"].iloc[-1] if df is not None and not df.empty else entry))
        adr20 = float(info.get("adr20") or 3.0)
        is_free = stop >= entry
        risk_free_cnt += 1 if is_free else 0
        at_risk_cnt += 0 if is_free else 1
        open_risk_dollars = 0.0 if is_free else max(0.0, (entry - stop) * shares)

        unit_risk = abs(entry - init_stop) if abs(entry - init_stop) > 1e-6 else entry * (adr20 / 100.0)
        unrealized_pct = (close / entry - 1.0) * 100.0 if entry > 0 else 0.0
        unrealized_r = (close - entry) / unit_risk if unit_risk > 0 else 0.0
        lock_target = round(entry + lock_r * unit_risk, 2)

        total_mkt_val += close * shares
        total_open_risk += open_risk_dollars
        entry_date_str = item.get("entryDate")
        days_held = int((df.index > pd.Timestamp(entry_date_str)).sum()) if (entry_date_str and df is not None and not df.empty) else 0
        low3 = float(df["Low"].tail(3).min()) if (df is not None and not df.empty) else stop
        low_prev = float(df["Low"].iloc[-2]) if (df is not None and len(df) >= 2) else stop
        raw_prof = pos_cfg.get("strategyProfile")
        profile = get_strategy_profile(raw_prof if raw_prof else "CLASSIC_MOAT")
        burst_verdict = evaluate_burst_exit(
            sym=sym, shares_txt=_fmt_qty(shares), entry=entry, stop=stop, close=close,
            days_held=days_held, low_prev=low_prev, profile=profile,
        )
        if burst_verdict is not None:
            v_code, v_label, tos_cmd, reason = burst_verdict
        else:
            v_code, v_label, tos_cmd, reason = _decide_action(
                sym=sym, shares=shares, entry=entry, stop=stop, close=close,
                pct1d=float(info.get("pct_1d") or 0.0),
                ema10=float(info.get("ema10") or close),
                ema20=float(info.get("ema20") or close),
                ema21=float(info.get("ema21") or close),
                rvol=float(info.get("rvol") or 1.0),
                dist_atr=float(info.get("dist_ema20_atr") or 0.0),
                is_risk_free=is_free, unrealized_r=unrealized_r, unrealized_pct=unrealized_pct,
                lock_r=lock_r, lock_target=lock_target, days_held=days_held,
                days_to_earn=earnings_map.get(sym), low3=low3,
            )
        sym_themes = themes_map.get(sym, [])
        held_themes.extend(sym_themes)
        if not is_free and open_risk_dollars > 0 and sym_themes:
            for th in dict.fromkeys(sym_themes[:2]):
                theme_risk_dollars[th] = theme_risk_dollars.get(th, 0.0) + open_risk_dollars
        evaluated.append(
            {
                "symbol": sym,
                "themes": sym_themes[:2],
                "shares": shares,
                "entryPrice": round(entry, 2),
                "stopPrice": round(stop, 2),
                "close": round(close, 2),
                "pct1d": round(float(info.get("pct_1d") or 0.0), 2),
                "unrealizedPct": round(unrealized_pct, 2),
                "unrealizedPnl": round((close - entry) * shares, 2),
                "unrealizedR": round(unrealized_r, 2),
                "riskState": "RISK_FREE" if is_free else "AT_RISK",
                "openRiskDollars": round(open_risk_dollars, 2),
                "openRiskPct": round(open_risk_dollars / equity * 100.0, 2) if equity > 0 else 0.0,
                "weightPct": round((close * shares / equity * 100.0), 1) if equity > 0 else 0.0,
                "lockTargetPrice": lock_target,
                "verdictCode": v_code,
                "verdictLabel": v_label,
                "reason": reason,
                "tosOrder": tos_cmd,
            }
        )

    open_heat_pct = round((total_open_risk / equity * 100.0) if equity > 0 else 0.0, 2)
    rem_heat_pct = round(max(0.0, max_heat_pct - open_heat_pct), 2)
    theme_heat_map = {
        th: round((dollars / equity * 100.0) if equity > 0 else 0.0, 2)
        for th, dollars in sorted(theme_risk_dollars.items())
    }
    blocked_themes = sorted(th for th, hp in theme_heat_map.items() if hp >= max_theme_heat_pct)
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
            "maxThemeHeatPct": max_theme_heat_pct,
            "maxSinglePosPct": max_single_pct,
            "lockProfitR": lock_r,
            "positionCount": len(evaluated),
            "riskFreeCount": risk_free_cnt,
            "atRiskCount": at_risk_cnt,
            "totalExposurePct": round((total_mkt_val / equity * 100.0) if equity > 0 else 0.0, 1),
            "openRiskDollars": round(total_open_risk, 2),
            "openHeatPct": open_heat_pct,
            "remainingHeatPct": rem_heat_pct,
            "canOpenNew": can_open_new,
            "gateNote": gate_note,
            "heldThemes": sorted(set(held_themes)),
            "themeHeatMap": theme_heat_map,
            "blockedThemes": blocked_themes,
        },
        "positions": evaluated,
    }


def move_position_stop(
    symbol: str,
    new_stop_price: float,
    *,
    note: str = "",
    path: Path | None = None,
) -> dict[str, Any]:
    """Update stopPrice for an existing open position (supports one-click Free-Roll breakeven move)."""
    sym = symbol.upper().strip()
    target_stop = round(float(new_stop_price), 2)
    if target_stop <= 0:
        raise ValueError("新止损价必须大于 0")

    def _mutate(cfg: dict[str, Any]) -> dict[str, Any]:
        for p in cfg.get("positions") or []:
            if str(p.get("symbol", "")).upper() == sym:
                entry = float(p["entryPrice"])
                p.setdefault("initialStop", float(p["stopPrice"]) if float(p["stopPrice"]) < entry else round(entry * 0.965, 2))
                p["stopPrice"] = target_stop
                if note.strip():
                    p["note"] = note.strip()
                cfg["updatedAt"] = ny_today_str()
                return dict(p)
        raise ValueError(f"未找到持仓标的 {sym}")

    return mutate_positions_config(_mutate, path=path)


def scale_out_position(
    symbol: str,
    sell_shares: float,
    *,
    move_stop_to_be: bool = True,
    note: str = "",
    path: Path | None = None,
) -> dict[str, Any]:
    """Reduce an open position by sell_shares, optionally pushing remaining stop to breakeven (Free Roll)."""
    sym = symbol.upper().strip()
    qty = round(float(sell_shares), 4)
    if qty <= 0:
        raise ValueError("减仓股数必须大于 0")

    def _mutate(cfg: dict[str, Any]) -> dict[str, Any]:
        positions = list(cfg.get("positions") or [])
        for idx, p in enumerate(positions):
            if str(p.get("symbol", "")).upper() != sym:
                continue
            cur_shares = float(p["shares"])
            if qty > cur_shares + 1e-6:
                raise ValueError(f"减仓股数 ({qty}) 超过当前持仓 ({cur_shares})")
            entry = float(p["entryPrice"])
            init_stop = float(p.get("initialStop") or (float(p["stopPrice"]) if float(p["stopPrice"]) < entry else round(entry * 0.965, 2)))
            entry_date = str(p.get("entryDate") or ny_today_str())
            rem = max(0.0, round(cur_shares - qty, 4))
            actual_sell = round(cur_shares - rem, 4)
            if rem <= 1e-4:
                positions.pop(idx)
            else:
                p["shares"] = int(round(rem)) if abs(rem - round(rem)) < 1e-4 else rem
                p["initialStop"] = init_stop
                if move_stop_to_be:
                    p["stopPrice"] = round(max(float(p["stopPrice"]), entry), 2)
                if note.strip():
                    p["note"] = note.strip()
            cfg["positions"] = positions
            cfg["updatedAt"] = ny_today_str()
            return {
                "symbol": sym,
                "soldShares": int(round(actual_sell)) if abs(actual_sell - round(actual_sell)) < 1e-4 else actual_sell,
                "remainingShares": int(round(rem)) if abs(rem - round(rem)) < 1e-4 else rem,
                "entryPrice": round(entry, 2),
                "initialStop": round(init_stop, 2),
                "entryDate": entry_date,
                "newStop": round(float(p["stopPrice"]), 2) if rem > 1e-4 else None,
            }
        raise ValueError(f"未找到持仓标的 {sym}")

    return mutate_positions_config(_mutate, path=path)
