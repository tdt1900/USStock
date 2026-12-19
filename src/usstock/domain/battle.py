"""Daily Live Battle Plan Engine: strictly <5 high-conviction picks, slot budget, live state machine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from usstock.core.io import BATTLE_DIR, atomic_write_json, file_lock, list_json_dates, read_json
from usstock.domain.broker import get_active_broker
from usstock.domain.positions import evaluate_portfolio, load_positions_config, mutate_positions_config
from usstock.domain.regime import compute_market_regime
from usstock.domain.strategies import get_strategy_profile, select_burst_candidates
from usstock.domain.tos import build_tos_order_plan
from usstock.domain.universe import (
    build_moat_map,
    build_stock_themes_map,
    compute_theme_resonance,
    load_active_universe,
    load_themes_config,
    load_universe_config,
)
from usstock.market.calendar import ny_now, ny_now_str, ny_today_str
from usstock.market.earnings import fetch_earnings_days_map
from usstock.market.indicators import detect_setups
from usstock.market.quotes import fetch_latest_move, fetch_ohlcv_batch

MAX_BATTLE_PICKS = 4  # Strictly < 5 picks per trading day
MAX_PER_THEME = 2
EARNINGS_AVOID_DAYS = 5
NEAR_TRIGGER_PCT = 1.0
MIN_SLOT_RISK_PCT = 0.35

_TERMINAL_STATES = frozenset({"FILLED", "SKIPPED"})
_ALERTABLE_STATES = frozenset({"NEAR_TRIGGER", "TRIGGERED", "CHASING_VOID", "INVALIDATED"})


def battle_path(trade_date: str, base_dir: Path | None = None) -> Path:
    return (base_dir or BATTLE_DIR) / f"{trade_date}.json"


def load_battle_plan(
    trade_date: str | None = None, *, base_dir: Path | None = None, strict_date: bool = False
) -> tuple[dict[str, Any] | None, list[str]]:
    root = base_dir or BATTLE_DIR
    dates = list_json_dates(root)
    if strict_date:
        target = trade_date if (trade_date and trade_date in dates) else None
    else:
        target = trade_date if (trade_date and trade_date in dates) else (dates[0] if dates else None)
    if not target:
        return None, dates
    doc = read_json(root / f"{target}.json")
    return (doc if isinstance(doc, dict) else None), dates


def _compute_stop_vs_adr(close: float, stop: float, adr20: float) -> float:
    if close <= 0 or adr20 <= 0 or stop >= close:
        return 9.9
    return round(((close - stop) / close * 100.0) / adr20, 2)


def _select_battle_candidates(
    scan_by_sym: dict[str, dict[str, Any]],
    strong_themes: set[str],
    held_syms: set[str],
    *,
    as_of: str,
    check_earnings: bool,
    earnings_days_map: dict[str, int] | None,
    blocked_themes: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Filter universe down to strictly <=4 high-conviction, non-extended, earnings-safe picks."""
    pool: list[tuple[float, dict[str, Any]]] = []
    excluded: list[dict[str, str]] = []

    for sym, info in scan_by_sym.items():
        if sym in held_syms:
            continue
        adr20 = info.get("adr20") or 0.0
        if adr20 < 2.2 or not info.get("uptrend"):
            continue
        if info["dist_ema20_atr"] > 2.0:
            continue
        stop_ratio = _compute_stop_vs_adr(info["close"], info["swing_stop"], adr20)
        if stop_ratio > 1.25:
            continue
        in_strong = any(t in strong_themes for t in info.get("themes", []))
        if not info.get("tags") and not in_strong:
            continue
        rank = float(info["score"]) + (12.0 if in_strong else 0.0)
        pool.append((rank, info))

    pool.sort(key=lambda item: item[0], reverse=True)
    top_slice = pool[:14]
    e_map = earnings_days_map if earnings_days_map is not None else (
        fetch_earnings_days_map([info["symbol"] for _, info in top_slice], as_of=as_of, use_cache=True)
        if check_earnings
        else {}
    )
    selected: list[dict[str, Any]] = []
    theme_counts: dict[str, int] = {}
    blocked = blocked_themes or set()

    for rank, info in top_slice:
        if len(selected) >= MAX_BATTLE_PICKS:
            break
        sym = info["symbol"]
        primary_theme = (info.get("themes") or ["核心池"])[0]
        if primary_theme in blocked:
            excluded.append({"symbol": sym, "reason": f"题材({primary_theme})持仓在险已达上限"})
            continue
        if theme_counts.get(primary_theme, 0) >= MAX_PER_THEME:
            excluded.append({"symbol": sym, "reason": f"同题材({primary_theme})已达上限 {MAX_PER_THEME} 只"})
            continue

        e_days = e_map.get(sym)
        if e_days is not None and 0 <= e_days <= EARNINGS_AVOID_DAYS:
            excluded.append({"symbol": sym, "reason": f"距财报仅 {e_days} 天（≤{EARNINGS_AVOID_DAYS}天避雷）"})
            continue

        item = dict(info)
        item["_rank"] = round(rank, 1)
        item["_in_strong"] = any(t in strong_themes for t in info.get("themes", []))
        item["_earnings_days"] = e_days
        selected.append(item)
        theme_counts[primary_theme] = theme_counts.get(primary_theme, 0) + 1

    return selected, excluded[:8]


def _build_pick_card(
    item: dict[str, Any],
    *,
    slot_code: str,
    slot_tier: str,
    slot_risk_pct: float,
    ps: dict[str, Any],
    prev_pick: dict[str, Any] | None,
) -> dict[str, Any]:
    sym = item["symbol"]
    tos_ord = build_tos_order_plan(
        symbol=sym, close=item["close"], adr20_pct=item["adr20"] or 3.0,
        dist_ema20_atr=item["dist_ema20_atr"], ema10=item["ema10"], ema20=item["ema20"],
        pivot_high=item["pivot_high"], stop_price=item["swing_stop"],
        equity=ps["accountEquity"], risk_pct=slot_risk_pct, remaining_heat_pct=slot_risk_pct,
        max_single_pos_pct=ps["maxSinglePosPct"], lock_profit_r=ps["lockProfitR"], can_open_new=True,
    )
    prev_state = (prev_pick or {}).get("state")
    keep_terminal = prev_state in _TERMINAL_STATES
    return {
        "symbol": sym, "slot": slot_code, "slotTier": slot_tier, "rankScore": item["_rank"],
        "moatTier": item.get("moat_tier") or "EMERGING_MOAT",
        "themes": (item.get("themes") or ["核心池"])[:2],
        "themeResonance": "🔥主线共振" if item["_in_strong"] else "独立强势",
        "setups": item.get("tags") or [], "refClose": item["close"], "adr20Pct": item["adr20"],
        "dist20emaAtr": item["dist_ema20_atr"], "earningsDays": item.get("_earnings_days"),
        "orderMode": tos_ord["orderMode"], "entryTrigger": tos_ord["entryTrigger"],
        "limitCap": tos_ord["limitCap"], "stopPrice": tos_ord["stopPrice"],
        "stopVsAdr": tos_ord["stopVsAdr"], "lockTargetPrice": tos_ord["lockTargetPrice"],
        "target3R": tos_ord["target3R"], "plannedShares": tos_ord["shares"],
        "plannedRiskPct": tos_ord["riskPct"], "plannedPosPct": tos_ord["positionPct"],
        "tosOrder": tos_ord,
        "livePrice": (prev_pick or {}).get("livePrice"), "liveChgPct": (prev_pick or {}).get("liveChgPct"),
        "liveExtVol": (prev_pick or {}).get("liveExtVol"), "liveTs": (prev_pick or {}).get("liveTs", ""),
        "distToTriggerPct": (prev_pick or {}).get("distToTriggerPct"),
        "state": prev_state if keep_terminal else "ARMED",
        "stateLabel": (prev_pick or {}).get("stateLabel", "待触发") if keep_terminal else "待触发",
        "fillPrice": (prev_pick or {}).get("fillPrice") if keep_terminal else None,
        "filledShares": (prev_pick or {}).get("filledShares") if keep_terminal else None,
        "filledAt": (prev_pick or {}).get("filledAt") if keep_terminal else None,
        "skipReason": (prev_pick or {}).get("skipReason", "") if keep_terminal else "",
    }


def evaluate_pick_live_state(pick: dict[str, Any], live_price: float) -> tuple[str, str, float]:
    """Compute live tactical state & distance-to-trigger (%) for a single battle pick."""
    if pick.get("state") in _TERMINAL_STATES:
        return str(pick["state"]), str(pick.get("stateLabel") or pick["state"]), 0.0

    trigger = float(pick["entryTrigger"])
    limit_cap = float(pick["limitCap"])
    stop_p = float(pick["stopPrice"])
    mode = str(pick.get("orderMode") or "BREAKOUT_STP_LMT")

    dist_pct = round((live_price / trigger - 1.0) * 100.0, 2) if trigger > 0 else 0.0
    if live_price <= stop_p:
        return "INVALIDATED", "🔴 盘中破止损·作废", dist_pct

    if mode == "PULLBACK_LIMIT":
        if live_price <= trigger:
            return "TRIGGERED", "🎯 回踩到位·可挂限价买入", dist_pct
        if dist_pct <= NEAR_TRIGGER_PCT:
            return "NEAR_TRIGGER", "🟡 临近回踩买点 (≤1%)", dist_pct
        return "ARMED", "🔵 蓄势待发", dist_pct

    if live_price > limit_cap:
        return "CHASING_VOID", "⛔ 突破超追价上限·禁止追高", dist_pct
    if live_price >= trigger:
        return "TRIGGERED", "🎯 触发突破买点·立刻执行", dist_pct
    if (trigger - live_price) / trigger * 100.0 <= NEAR_TRIGGER_PCT:
        return "NEAR_TRIGGER", "🟡 距突破点 ≤1%·准备扣扳机", dist_pct
    return "ARMED", "🔵 蓄势待发", dist_pct


def generate_battle_plan(
    *,
    use_cache: bool = True,
    check_earnings: bool = True,
    save: bool = True,
    base_dir: Path | None = None,
    ohlcv_override: dict[str, pd.DataFrame] | None = None,
    earnings_days_map: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Generate today's strict <5-pick live battle plan with slot-based heat budgeting."""
    now_ny = ny_now()
    cfg = load_universe_config()
    tickers, _ = load_active_universe()
    moat_map = build_moat_map(cfg)
    themes_cfg = load_themes_config()
    themes_map = build_stock_themes_map(themes_cfg)
    pos_cfg = load_positions_config()
    held_syms = {str(p["symbol"]).upper() for p in pos_cfg.get("positions", []) if float(p.get("shares", 0)) > 0}

    if ohlcv_override is not None:
        ohlcv = ohlcv_override
    else:
        all_syms = list(
            dict.fromkeys(
                cfg.get("benchmarks", ["SPY", "QQQ", "IWM"])
                + list((cfg.get("macro") or {"VIX": "^VIX", "TNX": "^TNX"}).values())
                + list((cfg.get("sector_etfs") or {}).keys())
                + tickers
                + sorted(held_syms)
            )
        )
        ohlcv = fetch_ohlcv_batch(all_syms, period="1y", interval="1d", use_cache=use_cache, cache_tag="daily1y")

    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY benchmark data unavailable for battle plan.")
    spy_close = spy_df["Close"]

    reg_data = compute_market_regime(ohlcv, save_cache=True)
    r_status = reg_data["regime"]["status"]
    trade_date = now_ny.strftime("%Y-%m-%d")
    as_of = reg_data["asOf"] or trade_date

    port_eval = evaluate_portfolio(pos_cfg, ohlcv, spy_close, regime_status=r_status, as_of_date=as_of)
    ps = port_eval["summary"]

    existing_doc = read_json(battle_path(trade_date, base_dir)) or {}
    prev_by_sym = {str(p["symbol"]).upper(): p for p in existing_doc.get("picks", []) if isinstance(p, dict)}

    picks: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    default_risk = float(ps["defaultRiskPct"])
    rem_heat = float(ps["remainingHeatPct"])

    profile = get_strategy_profile(pos_cfg.get("strategyProfile"))
    is_burst = profile["mode"] == "BURST"
    red_locked = (r_status == "RED") and not profile.get("allowRegimeRed", False)
    slot_cap = int(profile.get("maxSlots") or MAX_BATTLE_PICKS)
    if is_burst:
        slot_cap = max(0, slot_cap - len(held_syms))
    if red_locked or rem_heat < MIN_SLOT_RISK_PCT or (not is_burst and not ps["canOpenNew"]):
        mode, mode_note, max_slots = "DEFENSE_LOCKED", ps["gateNote"], 0
    elif is_burst and slot_cap == 0:
        mode, mode_note, max_slots = (
            "DEFENSE_LOCKED",
            f"[{profile['shortName']}] 已持仓 {len(held_syms)} 只，占满策略上限 {profile['maxSlots']} 槽，暂不开新仓。",
            0,
        )
    else:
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
        if is_burst:
            selected, excluded = select_burst_candidates(scan_by_sym, strong_themes, held_syms, profile)
        else:
            selected, excluded = _select_battle_candidates(
                scan_by_sym, strong_themes, held_syms,
                as_of=as_of, check_earnings=check_earnings, earnings_days_map=earnings_days_map,
                blocked_themes=set(ps.get("blockedThemes") or []),
            )
        slot_budget, primary_budgets = rem_heat, []
        while slot_budget >= MIN_SLOT_RISK_PCT and len(primary_budgets) < slot_cap:
            alloc = round(min(default_risk, slot_budget), 2)
            primary_budgets.append(alloc)
            slot_budget = round(slot_budget - alloc, 2)
        max_slots = len(primary_budgets)
        for idx, item in enumerate(selected):
            slot_code = f"A{idx + 1}" if idx < max_slots else f"B{idx - max_slots + 1}"
            slot_tier = "PRIMARY" if idx < max_slots else "BACKUP"
            s_risk = primary_budgets[idx] if idx < max_slots else round(min(default_risk, rem_heat), 2)
            picks.append(_build_pick_card(item, slot_code=slot_code, slot_tier=slot_tier, slot_risk_pct=s_risk, ps=ps, prev_pick=prev_by_sym.get(item["symbol"])))
        mode = "ACTIVE_HUNT" if picks else "NO_QUALIFIED_SETUP"
        mode_note = (
            f"[{profile['shortName']}] 锁定 {len(picks)} 只高爆发标的（主攻 {min(max_slots, len(picks))} 槽 · 单笔风险 ≤{default_risk:.2f}% · 剩余 {rem_heat:.2f}%）。"
            if picks else f"[{profile['shortName']}] 当前无符合高确定性标准的标的，宁缺毋滥、空仓等待。"
        )
    used_slots = sum(1 for p in picks if p["state"] == "FILLED")
    doc: dict[str, Any] = {
        "date": trade_date, "asOfDaily": as_of, "strategyProfile": profile["id"], "strategyName": profile["name"],
        "generatedAt": now_ny.strftime("%Y-%m-%d %H:%M ET"),
        "refreshedAt": existing_doc.get("refreshedAt", ""),
        "mode": mode, "modeNote": mode_note, "regime": reg_data["regime"],
        "broker": get_active_broker().status(),
        "budget": {
            "accountEquity": ps["accountEquity"], "defaultRiskPct": default_risk,
            "openHeatPct": ps["openHeatPct"], "maxOpenHeatPct": ps["maxOpenHeatPct"],
            "remainingHeatPct": rem_heat, "maxSlots": max_slots,
            "usedSlots": used_slots, "remainingSlots": max(0, max_slots - used_slots),
        },
        "picks": picks, "excluded": excluded,
        "positionAlerts": existing_doc.get("positionAlerts", []),
        "alertedStates": existing_doc.get("alertedStates", {}),
    }
    if save:
        path = battle_path(trade_date, base_dir)
        with file_lock(path.with_suffix(".lock")):
            atomic_write_json(path, doc)
    return doc


def refresh_battle_live(
    trade_date: str | None = None,
    *,
    save: bool = True,
    base_dir: Path | None = None,
    moves_override: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Poll live quotes for <=4 battle picks & open positions, update states, and return newly triggered alerts."""
    target_date = trade_date or ny_today_str()
    doc, _ = load_battle_plan(target_date, base_dir=base_dir, strict_date=True)
    if not doc:
        doc = generate_battle_plan(use_cache=True, check_earnings=False, save=save, base_dir=base_dir)

    pos_cfg = load_positions_config()
    positions_raw = pos_cfg.get("positions", [])
    lock_r = float(pos_cfg.get("lockProfitR", 2.0))
    pick_syms = [str(p["symbol"]).upper() for p in doc.get("picks", [])]
    pos_syms = [str(p["symbol"]).upper() for p in positions_raw]
    all_syms = list(dict.fromkeys(pick_syms + pos_syms))

    moves = moves_override if moves_override is not None else fetch_latest_move(all_syms, is_equity=True)
    alerted: dict[str, str] = dict(doc.get("alertedStates") or {})
    new_alerts: list[str] = []

    for pick in doc.get("picks", []):
        sym = str(pick["symbol"]).upper()
        mv = moves.get(sym)
        if not mv:
            continue
        price = float(mv["price"])
        pick["livePrice"] = price
        pick["liveChgPct"] = mv.get("chg_pct")
        pick["liveExtVol"] = mv.get("ext_vol")
        pick["liveTs"] = mv.get("ts", "")
        state, label, dist = evaluate_pick_live_state(pick, price)
        pick["state"] = state
        pick["stateLabel"] = label
        pick["distToTriggerPct"] = dist
        a_key = f"pick:{sym}"
        if state in _ALERTABLE_STATES and alerted.get(a_key) != state:
            alerted[a_key] = state
            new_alerts.append(
                f"[{pick['slot']}] {sym} {label} | 现价 ${price:.2f} (触发 ${pick['entryTrigger']:.2f} / 上限 ${pick['limitCap']:.2f} / 止损 ${pick['stopPrice']:.2f})"
            )

    pos_alerts: list[dict[str, Any]] = []
    for pos in positions_raw:
        sym = str(pos["symbol"]).upper()
        mv = moves.get(sym)
        if not mv:
            continue
        price = float(mv["price"])
        entry, stop = float(pos["entryPrice"]), float(pos["stopPrice"])
        init_stop = float(pos.get("initialStop") or (stop if stop < entry else entry * 0.965))
        target_lock = round(entry + lock_r * max(0.01, abs(entry - init_stop)), 2)
        p_state, p_msg = "NORMAL", ""
        if price <= stop:
            p_state, p_msg = "STOP_HIT", f"🔴 持仓破止损 {sym}: 现价 ${price:.2f} ≤ 止损 ${stop:.2f}，立即执行止损！"
        elif stop < entry and price >= target_lock:
            p_state, p_msg = "FREE_ROLL_READY", f"🎯 持仓达 +{lock_r:.1f}R {sym}: 现价 ${price:.2f} ≥ ${target_lock:.2f}，可减半锁利并推保本！"
        if p_msg:
            pos_alerts.append({"symbol": sym, "state": p_state, "price": price, "message": p_msg})
            a_key = f"pos:{sym}"
            if alerted.get(a_key) != p_state:
                alerted[a_key] = p_state
                new_alerts.append(p_msg)

    doc["refreshedAt"] = ny_now_str("%Y-%m-%d %H:%M ET")
    doc["positionAlerts"] = pos_alerts
    doc["alertedStates"] = alerted
    if save:
        path = battle_path(str(doc["date"]), base_dir)
        with file_lock(path.with_suffix(".lock")):
            atomic_write_json(path, doc)
    return doc, new_alerts


def mark_pick_filled(
    trade_date: str,
    symbol: str,
    *,
    fill_price: float,
    shares: float,
    stop_price: float | None = None,
    note: str = "",
    base_dir: Path | None = None,
    positions_path: Path | None = None,
) -> dict[str, Any]:
    """Confirm a live fill: write position with initialStop & entryDate, and update battle ledger."""
    sym = symbol.upper().strip()
    path = battle_path(trade_date, base_dir)
    with file_lock(path.with_suffix(".lock")):
        doc = read_json(path)
        if not isinstance(doc, dict):
            raise ValueError(f"未找到 {trade_date} 的作战单")
        target = next((p for p in doc.get("picks", []) if str(p.get("symbol", "")).upper() == sym), None)
        if target is None:
            raise ValueError(f"作战单中不存在标的 {sym}")
        eff_stop = round(float(stop_price if stop_price and stop_price > 0 else target["stopPrice"]), 2)
        eff_price = round(float(fill_price), 2)
        eff_shares = int(round(shares)) if abs(shares - round(shares)) < 1e-4 else round(float(shares), 4)
        if eff_price <= 0 or eff_shares <= 0 or eff_stop <= 0:
            raise ValueError("成交价、股数与止损价必须大于 0")

        def _add_pos(cfg: dict[str, Any]) -> None:
            positions = list(cfg.get("positions") or [])
            rec = {
                "symbol": sym,
                "shares": eff_shares,
                "entryPrice": eff_price,
                "stopPrice": eff_stop,
                "initialStop": eff_stop,
                "entryDate": trade_date,
                "note": note.strip() or f"Battle {trade_date} ({target['slot']})",
            }
            for p in positions:
                if str(p.get("symbol", "")).upper() == sym:
                    old_sh, old_ep = float(p.get("shares", 0)), float(p.get("entryPrice", eff_price))
                    tot_sh = round(old_sh + eff_shares, 4)
                    avg_ep = round((old_sh * old_ep + eff_shares * eff_price) / tot_sh, 2) if tot_sh > 0 else eff_price
                    p["shares"] = int(round(tot_sh)) if abs(tot_sh - round(tot_sh)) < 1e-4 else tot_sh
                    p["entryPrice"] = avg_ep
                    p["stopPrice"] = round(max(float(p.get("stopPrice", eff_stop)), eff_stop), 2)
                    p.setdefault("initialStop", eff_stop)
                    p.setdefault("entryDate", trade_date)
                    p["note"] = note.strip() or f"{p.get('note', '')} + {target['slot']}".strip(" +")
                    break
            else:
                positions.append(rec)
            cfg["updatedAt"] = ny_today_str()
            cfg["positions"] = positions

        mutate_positions_config(_add_pos, path=positions_path)

        target["state"] = "FILLED"
        target["stateLabel"] = "✅ 已成交·转入持仓"
        target["fillPrice"] = eff_price
        target["filledShares"] = eff_shares
        target["filledAt"] = ny_now_str("%Y-%m-%d %H:%M ET")
        used = sum(1 for p in doc.get("picks", []) if p.get("state") == "FILLED")
        budget = doc.setdefault("budget", {})
        budget["usedSlots"] = used
        budget["remainingSlots"] = max(0, int(budget.get("maxSlots", 0)) - used)
        atomic_write_json(path, doc)
        return doc


def mark_pick_skipped(trade_date: str, symbol: str, *, reason: str = "", base_dir: Path | None = None) -> dict[str, Any]:
    """Mark a battle pick as skipped with an audit reason."""
    sym = symbol.upper().strip()
    path = battle_path(trade_date, base_dir)
    with file_lock(path.with_suffix(".lock")):
        doc = read_json(path)
        if not isinstance(doc, dict):
            raise ValueError(f"未找到 {trade_date} 的作战单")
        target = next((p for p in doc.get("picks", []) if str(p.get("symbol", "")).upper() == sym), None)
        if target is None:
            raise ValueError(f"作战单中不存在标的 {sym}")
        target["state"] = "SKIPPED"
        target["stateLabel"] = "⏭️ 已放弃"
        target["skipReason"] = reason.strip() or "盘面承接不及预期"
        atomic_write_json(path, doc)
        return doc
