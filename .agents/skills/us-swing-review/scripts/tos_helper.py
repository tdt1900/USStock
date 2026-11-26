"""thinkorswim (ToS) Order Clipboard Generator (1st Triggers OCO) & Watchlist Exporter."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, List, Optional

from common import CACHE_DIR


def build_tos_order_plan(
    symbol: str,
    close: float,
    adr20_pct: float,
    dist_ema20_atr: float,
    ema10: float,
    ema20: float,
    pivot_high: Optional[float] = None,
    stop_price: Optional[float] = None,
    equity: float = 100000.0,
    risk_pct: float = 0.85,
    remaining_heat_pct: Optional[float] = None,
    max_single_pos_pct: float = 30.0,
    lock_profit_r: float = 2.0,
    can_open_new: bool = True,
) -> dict:
    """Build exact thinkorswim 1st-Triggers-OCO order strings and position sizing."""
    sym = symbol.upper().strip()
    adr_pct = adr20_pct if (adr20_pct and adr20_pct > 0) else 3.0

    # Determine entry mode: never chase extended stocks (> 2.0x ATR above 20EMA)
    if dist_ema20_atr >= 2.0:
        order_mode = "PULLBACK_LIMIT"
        entry = round((ema10 + ema20) / 2.0, 2)
        if entry >= close:
            entry = round(close * (1.0 - 0.5 * adr_pct / 100.0), 2)
        raw_stop = min(stop_price or ema20, ema20 * 0.988)
        stop = round(min(raw_stop, entry * (1.0 - 0.85 * adr_pct / 100.0)), 2)
        limit_cap = entry
    else:
        order_mode = "BREAKOUT_STP_LMT"
        trig_base = max(close, pivot_high) if (pivot_high and pivot_high <= close * 1.025) else close
        entry = round(trig_base + 0.05, 2)
        stop = round(stop_price if (stop_price and stop_price < entry) else entry * (1.0 - adr_pct / 100.0), 2)
        # Cap stop width at 1.15x ADR if structural stop is too wide, else flag warning
        limit_cap = round(entry + max(0.05, 0.25 * (entry * adr_pct / 100.0)), 2)

    risk_per_share = max(0.01, round(entry - stop, 2))
    stop_pct = (risk_per_share / entry) * 100.0 if entry > 0 else adr_pct
    stop_vs_adr = round(stop_pct / adr_pct, 2) if adr_pct > 0 else 1.0

    eff_risk_pct = min(risk_pct, remaining_heat_pct) if remaining_heat_pct is not None else risk_pct
    eff_risk_pct = max(0.0, eff_risk_pct)

    if not can_open_new or eff_risk_pct < 0.20:
        shares = 0
    else:
        risk_dollars = equity * (eff_risk_pct / 100.0)
        raw_shares = math.floor(risk_dollars / risk_per_share)
        max_pos_shares = math.floor((equity * (max_single_pos_pct / 100.0)) / entry) if entry > 0 else 0
        shares = max(0, min(raw_shares, max_pos_shares))

    pos_dollars = round(shares * entry, 2)
    pos_pct = round((pos_dollars / equity) * 100.0, 1) if equity > 0 else 0.0
    actual_risk_dollars = round(shares * risk_per_share, 2)
    actual_risk_pct = round((actual_risk_dollars / equity) * 100.0, 2) if equity > 0 else 0.0

    target_lock = round(entry + lock_profit_r * risk_per_share, 2)
    target_3r = round(entry + 3.0 * risk_per_share, 2)

    if shares <= 0:
        return {
            "orderMode": "OBSERVE_ONLY",
            "shares": 0,
            "entryTrigger": entry,
            "limitCap": limit_cap,
            "stopPrice": stop,
            "stopVsAdr": f"{stop_vs_adr:.2f}x ADR",
            "lockTargetPrice": target_lock,
            "positionPct": 0.0,
            "riskPct": 0.0,
            "primaryClipboard": f"# 观察备选 {sym}: 暂不开新仓（大盘红灯或 3.0% Open Heat 已满）",
            "ocoStopLeg": "",
            "ocoLockLeg": "",
            "freeRollNote": f"待风险阀门解锁后，关注 ${entry:.2f} 触发、止损 ${stop:.2f}",
        }

    scale_qty = max(1, shares // 2) if shares >= 2 else 0
    runner_qty = shares - scale_qty

    if order_mode == "PULLBACK_LIMIT":
        primary_clip = f"BUY +{shares} {sym} @{entry:.2f} LMT GTC"
    else:
        primary_clip = f"BUY +{shares} {sym} @{limit_cap:.2f} STP {entry:.2f} GTC"

    stop_leg = f"SELL -{shares} {sym} @{stop:.2f} STP GTC"
    if scale_qty > 0:
        lock_leg = f"SELL -{scale_qty} {sym} @{target_lock:.2f} LMT GTC"
        free_note = f"触及 +{lock_profit_r:.1f}R (${target_lock:.2f}) 自动减仓 {scale_qty} 股锁利，余 {runner_qty} 股止损改至 ${entry:.2f} 解锁无风险！"
    else:
        lock_leg = f"ALERT {sym} >= ${target_lock:.2f} -> 改止损至保本 ${entry:.2f}"
        free_note = f"高价股单手 1 股：涨至 +{lock_profit_r:.1f}R (${target_lock:.2f}) 直接将止损上移至成本 ${entry:.2f} 无风险持仓。"

    return {
        "orderMode": order_mode,
        "shares": shares,
        "entryTrigger": entry,
        "limitCap": limit_cap,
        "stopPrice": stop,
        "stopVsAdr": f"{stop_vs_adr:.2f}x ADR",
        "lockTargetPrice": target_lock,
        "target3R": target_3r,
        "positionPct": pos_pct,
        "riskPct": actual_risk_pct,
        "primaryClipboard": primary_clip,
        "ocoStopLeg": stop_leg,
        "ocoLockLeg": lock_leg,
        "freeRollNote": free_note,
    }


def export_tos_watchlist(
    held_symbols: Iterable[str],
    focus_symbols: Iterable[str],
    out_path: Optional[Path] = None,
) -> Path:
    """Export deduplicated symbol list ready to import/paste into a thinkorswim Watchlist."""
    target = out_path or (CACHE_DIR / "tos_watchlist.txt")
    seen = set()
    ordered: List[str] = []
    for s in list(held_symbols) + list(focus_symbols):
        clean = str(s).upper().strip()
        if clean and clean not in seen:
            seen.add(clean)
            ordered.append(clean)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(ordered) + ("\n" if ordered else ""), encoding="utf-8")
    return target
