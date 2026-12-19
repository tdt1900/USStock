"""Switchable USStock Strategy Profiles: SNIPER_EP, SNAPBACK_BURST, CLASSIC_MOAT (SSOT)."""

from __future__ import annotations

from typing import Any

import pandas as pd

STRATEGY_PROFILES: dict[str, dict[str, Any]] = {
    "SNIPER_EP": {
        "id": "SNIPER_EP",
        "name": "EP 单票重仓狙击",
        "shortName": "EP狙击",
        "badge": "实测 +78.2% / 回撤 -8.7% / PF 3.94",
        "description": "只抓跳空≥4%+放量≥1.8x+收阳上1/3的机构抢筹真爆发；单票满弹药狙击，2天不涨即走，+5%提保本，+15%或5天兑现。",
        "mode": "BURST",
        "defaultRiskPct": 2.5,
        "maxOpenHeatPct": 2.5,
        "maxThemeHeatPct": 2.5,
        "maxSinglePosPct": 90.0,
        "lockProfitR": 2.5,
        "maxSlots": 1,
        "maxHoldDays": 5,
        "deadCutDay": 2,
        "trailAfterPct": 5.0,
        "targetPct": 15.0,
        "hardStopPct": 4.5,
        "signalKeys": ("ep_burst",),
        "allowRegimeRed": True,
    },
    "SNAPBACK_BURST": {
        "id": "SNAPBACK_BURST",
        "name": "强势股急杀反包",
        "shortName": "Snapback",
        "badge": "实测 +72.3% / 回撤 -14.4% / PF 1.75",
        "description": "锁定20日涨≥8%且站稳SMA50的真强势股，等待连跌2-4天回踩20EMA后的阳线反包突破前高；3天死钱退出，+12%或6天兑现。",
        "mode": "BURST",
        "defaultRiskPct": 2.0,
        "maxOpenHeatPct": 4.0,
        "maxThemeHeatPct": 2.0,
        "maxSinglePosPct": 75.0,
        "lockProfitR": 2.0,
        "maxSlots": 2,
        "maxHoldDays": 6,
        "deadCutDay": 3,
        "trailAfterPct": 5.0,
        "targetPct": 12.0,
        "hardStopPct": 4.5,
        "signalKeys": ("snapback_burst",),
        "allowRegimeRed": True,
    },
    "CLASSIC_MOAT": {
        "id": "CLASSIC_MOAT",
        "name": "稳健护城河波段",
        "shortName": "护城河波段",
        "badge": "经典低回撤 · 分散 ≤4 只",
        "description": "聚焦宽护城河核心龙头，WedgePop/EMACrossback/VCP结构共振，+2.0R减半锁利推保本，红灯与Open Heat双阀门防守。",
        "mode": "SWING",
        "defaultRiskPct": 0.85,
        "maxOpenHeatPct": 3.0,
        "maxThemeHeatPct": 1.5,
        "maxSinglePosPct": 30.0,
        "lockProfitR": 2.0,
        "maxSlots": 4,
        "maxHoldDays": 0,
        "deadCutDay": 5,
        "trailAfterPct": 0.0,
        "targetPct": 0.0,
        "hardStopPct": 0.0,
        "signalKeys": (),
        "allowRegimeRed": False,
    },
}

DEFAULT_STRATEGY_ID = "SNIPER_EP"


def get_strategy_profile(profile_id: str | None) -> dict[str, Any]:
    key = str(profile_id or DEFAULT_STRATEGY_ID).upper().strip()
    return dict(STRATEGY_PROFILES.get(key) or STRATEGY_PROFILES[DEFAULT_STRATEGY_ID])


def list_strategy_profiles(active_id: str | None = None) -> list[dict[str, Any]]:
    cur = get_strategy_profile(active_id)["id"]
    out: list[dict[str, Any]] = []
    for key in ("SNIPER_EP", "SNAPBACK_BURST", "CLASSIC_MOAT"):
        item = dict(STRATEGY_PROFILES[key])
        item["active"] = key == cur
        out.append(item)
    return out


def apply_strategy_profile(cfg: dict[str, Any], profile_id: str) -> dict[str, Any]:
    """Apply a strategy preset's risk/sizing fields onto positions config dict."""
    prof = get_strategy_profile(profile_id)
    cfg["strategyProfile"] = prof["id"]
    for field in ("defaultRiskPct", "maxOpenHeatPct", "maxThemeHeatPct", "maxSinglePosPct", "lockProfitR"):
        cfg[field] = prof[field]
    return prof


def compute_bar_position(high_p: float, low_p: float, close_p: float) -> float:
    """Return close position within the day's high-low range (0.0 = low, 1.0 = high)."""
    rng = high_p - low_p
    return round((close_p - low_p) / rng, 3) if rng > 1e-6 else 0.5


def detect_burst_signals(d: pd.DataFrame) -> dict[str, Any]:
    """Detect fast-in fast-out EP_BURST and SNAPBACK_BURST signals on the latest bar."""
    out = {"bar_pos": 0.5, "ep_burst": False, "ep_score": 0.0, "snapback_burst": False, "snapback_score": 0.0}
    if len(d) < 25:
        return out
    last = d.iloc[-1]
    prev = d.iloc[-2]
    op, hi, lo, cl = float(last["Open"]), float(last["High"]), float(last["Low"]), float(last["Close"])
    bp = compute_bar_position(hi, lo, cl)
    out["bar_pos"] = bp

    gap = float(last["GapPct"]) if pd.notna(last.get("GapPct")) else 0.0
    rvol = float(last["RVOL20"]) if pd.notna(last.get("RVOL20")) else 0.0
    if gap >= 4.0 and rvol >= 1.8 and cl >= op and bp >= 0.65:
        out["ep_burst"] = True
        out["ep_score"] = round(gap * rvol, 2)

    pct20 = float(last["Pct20D"]) if pd.notna(last.get("Pct20D")) else 0.0
    sma50 = float(last["SMA50"]) if pd.notna(last.get("SMA50")) else float("nan")
    recent = d.iloc[-5:-1]
    red_days = int((recent["Close"] < recent["Open"]).sum())
    touched_ema = bool((recent["Low"] <= recent["EMA20"] * 1.015).any()) if "EMA20" in recent.columns else False
    if pd.notna(sma50) and pct20 >= 8.0 and cl > sma50 and red_days >= 2 and touched_ema and cl > float(prev["High"]) and cl > op:
        out["snapback_burst"] = True
        out["snapback_score"] = round(pct20 * (1.0 + bp), 2)
    return out


def evaluate_burst_exit(
    *,
    sym: str,
    shares_txt: str,
    entry: float,
    stop: float,
    close: float,
    days_held: int,
    low_prev: float,
    profile: dict[str, Any],
) -> tuple[str, str, str, str] | None:
    """Return fast-in fast-out verdict tuple if a BURST rule fires, else None."""
    if profile.get("mode") != "BURST":
        return None
    ret_pct = (close / entry - 1.0) * 100.0 if entry > 0 else 0.0
    target_pct = float(profile.get("targetPct") or 15.0)
    trail_pct = float(profile.get("trailAfterPct") or 5.0)
    dead_day = int(profile.get("deadCutDay") or 2)
    max_hold = int(profile.get("maxHoldDays") or 5)

    if close <= stop:
        return (
            "SELL_STOP_BROKEN",
            "🔴 触及硬止损·立刻出清",
            f"SELL -{shares_txt} {sym} MKT",
            f"收盘 ${close:.2f} ≤ 止损 ${stop:.2f}，快进快出策略绝不扛单。",
        )
    if ret_pct >= target_pct:
        return (
            "BURST_TARGET_HIT",
            f"🎯 达 +{target_pct:.0f}% 爆发目标·全额兑现",
            f"SELL -{shares_txt} {sym} @{close:.2f} LMT DAY",
            f"短线已飙升 {ret_pct:+.1f}% (≥+{target_pct:.0f}%)，趁高情绪全额落袋腾出弹药！",
        )
    if days_held >= max_hold:
        return (
            "TIME_EXIT",
            f"⏱️ 满 {max_hold} 日时间出口·全额兑现",
            f"SELL -{shares_txt} {sym} @{close:.2f} LMT DAY",
            f"已持仓 {days_held} 个交易日（{ret_pct:+.1f}%），达到快出清周期，换股狙击新爆发。",
        )
    if days_held >= dead_day and ret_pct < 1.0 and stop < entry:
        return (
            "DEAD_MONEY_CUT",
            f"🟠 T+{dead_day} 死钱未爆发·尾盘走人",
            f"SELL -{shares_txt} {sym} @{close:.2f} LMT DAY",
            f"持仓 {days_held} 天仍未脱离成本区 ({ret_pct:+.1f}% < +1%)，快速斩仓释放资金。",
        )
    if ret_pct >= trail_pct:
        new_stop = round(max(stop, entry * 1.005, low_prev * 0.998), 2)
        return (
            "TRAIL_LOCKED",
            f"🟢 已超 +{trail_pct:.0f}%·止损提至保本/前低",
            f"SELL -{shares_txt} {sym} @{new_stop:.2f} STP GTC",
            f"浮盈 {ret_pct:+.1f}% 已激活移动锁利，立刻将止损上移至 ${new_stop:.2f} 锁定利润！",
        )
    return None


def select_burst_candidates(
    scan_by_sym: dict[str, dict[str, Any]],
    strong_themes: set[str],
    held_syms: set[str],
    profile: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Select strictly maxSlots high-burst EP or Snapback candidates for BURST strategy profiles."""
    max_slots = int(profile.get("maxSlots") or 1)
    hard_stop_pct = float(profile.get("hardStopPct") or 4.5)
    sig_keys = tuple(profile.get("signalKeys") or ("ep_burst",))
    pool: list[tuple[float, dict[str, Any]]] = []
    for sym, info in scan_by_sym.items():
        if sym in held_syms:
            continue
        matched = [k for k in sig_keys if info.get(k)]
        if not matched:
            continue
        sc = float(info.get("ep_score") or 0.0) if "ep_burst" in matched else float(info.get("snapback_score") or 0.0)
        cl = float(info["close"])
        adr = float(info.get("adr20") or 3.5)
        eff_stop_pct = min(hard_stop_pct, max(3.0, adr * 1.1))
        item = dict(info)
        item.setdefault("symbol", sym)
        item["swing_stop"] = round(cl * (1.0 - eff_stop_pct / 100.0), 2)
        item["_rank"] = round(sc, 1)
        item["_in_strong"] = any(t in strong_themes for t in info.get("themes", []))
        item["_earnings_days"] = None
        item["_burst_target"] = round(cl * (1.0 + float(profile.get("targetPct") or 15.0) / 100.0), 2)
        item["_burst_trail"] = round(cl * (1.0 + float(profile.get("trailAfterPct") or 5.0) / 100.0), 2)
        pool.append((sc, item))
    pool.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in pool[:max_slots]], []
