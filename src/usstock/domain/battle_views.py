"""Multi-strategy battle plan builders and zero-latency view resolvers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from usstock.domain.strategies import (
    STRATEGY_PROFILES,
    get_strategy_profile,
    list_strategy_profiles,
    select_burst_candidates,
)

STRATEGY_ORDER: tuple[str, ...] = ("SNIPER_EP", "SNAPBACK_BURST", "CLASSIC_MOAT")
MIN_SLOT_RISK_PCT = 0.35
MAX_BATTLE_PICKS = 4
NEAR_TRIGGER_PCT = 1.0
_TERMINAL_STATES = frozenset({"FILLED", "SKIPPED"})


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


def locate_pick_containers(
    doc: dict[str, Any], sym: str, strategy_id: str | None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Find the target pick dict and every strategy plan container holding that symbol."""
    plans_map = doc.get("plansByStrategy") if isinstance(doc.get("plansByStrategy"), dict) else None
    target: dict[str, Any] | None = None
    containers: list[dict[str, Any]] = []
    if plans_map:
        if strategy_id and isinstance(plans_map.get(strategy_id), dict):
            plan = plans_map[strategy_id]
            target = next((p for p in plan.get("picks", []) if str(p.get("symbol", "")).upper() == sym), None)
            if target is not None:
                containers.append(plan)
        if target is None:
            for plan in plans_map.values():
                if not isinstance(plan, dict):
                    continue
                found = next((p for p in plan.get("picks", []) if str(p.get("symbol", "")).upper() == sym), None)
                if found is not None:
                    if target is None:
                        target = found
                    containers.append(plan)
    if target is None:
        target = next((p for p in doc.get("picks", []) if str(p.get("symbol", "")).upper() == sym), None)
    return target, containers


def build_single_strategy_plan(
    *,
    profile: dict[str, Any],
    r_status: str,
    ps: dict[str, Any],
    held_syms: set[str],
    scan_by_sym: dict[str, dict[str, Any]],
    strong_themes: set[str],
    prev_by_sym: dict[str, dict[str, Any]],
    as_of: str,
    check_earnings: bool,
    earnings_days_map: dict[str, int] | None,
    select_swing_fn: Callable[..., tuple[list[dict[str, Any]], list[dict[str, str]]]],
    build_pick_card_fn: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Compute one strategy's mode, slot budget, picks, and exclusions from shared scan data."""
    picks: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    default_risk = float(ps["defaultRiskPct"])
    rem_heat = float(ps["remainingHeatPct"])
    is_burst = profile["mode"] == "BURST"
    red_locked = (r_status == "RED") and not profile.get("allowRegimeRed", False)
    slot_cap = int(profile.get("maxSlots") or MAX_BATTLE_PICKS)
    if is_burst:
        slot_cap = max(0, slot_cap - len(held_syms))

    if red_locked or rem_heat < MIN_SLOT_RISK_PCT or (not is_burst and not ps["canOpenNew"]):
        mode, mode_note, max_slots = "DEFENSE_LOCKED", str(ps["gateNote"]), 0
    elif is_burst and slot_cap == 0:
        mode = "DEFENSE_LOCKED"
        mode_note = f"[{profile['shortName']}] 已持仓 {len(held_syms)} 只，占满策略上限 {profile['maxSlots']} 槽，暂不开新仓。"
        max_slots = 0
    else:
        if is_burst:
            selected, excluded = select_burst_candidates(scan_by_sym, strong_themes, held_syms, profile)
        else:
            selected, excluded = select_swing_fn(
                scan_by_sym,
                strong_themes,
                held_syms,
                as_of=as_of,
                check_earnings=check_earnings,
                earnings_days_map=earnings_days_map,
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
            card = build_pick_card_fn(
                item,
                slot_code=slot_code,
                slot_tier=slot_tier,
                slot_risk_pct=s_risk,
                ps=ps,
                prev_pick=prev_by_sym.get(item["symbol"]),
            )
            card["strategyProfile"] = profile["id"]
            card["strategyShortName"] = profile["shortName"]
            picks.append(card)
        mode = "ACTIVE_HUNT" if picks else "NO_QUALIFIED_SETUP"
        mode_note = (
            f"[{profile['shortName']}] 锁定 {len(picks)} 只高爆发标的（主攻 {min(max_slots, len(picks))} 槽 · 单笔风险 ≤{default_risk:.2f}% · 剩余 {rem_heat:.2f}%）。"
            if picks
            else f"[{profile['shortName']}] 当前无符合高确定性标准的标的，宁缺毋滥、空仓等待。"
        )

    used_slots = sum(1 for p in picks if p["state"] == "FILLED")
    return {
        "strategyProfile": profile["id"],
        "strategyName": profile["name"],
        "strategyShortName": profile["shortName"],
        "mode": mode,
        "modeNote": mode_note,
        "budget": {
            "accountEquity": ps["accountEquity"],
            "defaultRiskPct": default_risk,
            "openHeatPct": ps["openHeatPct"],
            "maxOpenHeatPct": ps["maxOpenHeatPct"],
            "remainingHeatPct": rem_heat,
            "maxSlots": max_slots,
            "usedSlots": used_slots,
            "remainingSlots": max(0, max_slots - used_slots),
        },
        "picks": picks,
        "excluded": excluded,
    }


def extract_plans_map(doc: dict[str, Any] | None, *, fallback_strategy_id: str) -> dict[str, dict[str, Any]]:
    """Return a normalized {strategy_id: plan_dict} mapping from new or legacy battle docs."""
    if not isinstance(doc, dict):
        return {}
    raw = doc.get("plansByStrategy")
    if isinstance(raw, dict) and raw:
        out: dict[str, dict[str, Any]] = {}
        for sid, plan in raw.items():
            if not isinstance(plan, dict):
                continue
            prof = get_strategy_profile(sid)
            p_copy = dict(plan)
            p_copy.setdefault("strategyProfile", prof["id"])
            p_copy.setdefault("strategyName", prof["name"])
            p_copy.setdefault("strategyShortName", prof["shortName"])
            out[prof["id"]] = p_copy
        if out:
            return out
    sid = get_strategy_profile(doc.get("strategyProfile") or fallback_strategy_id)["id"]
    prof = get_strategy_profile(sid)
    return {
        sid: {
            "strategyProfile": sid,
            "strategyName": doc.get("strategyName") or prof["name"],
            "strategyShortName": prof["shortName"],
            "mode": doc.get("mode", "NO_QUALIFIED_SETUP"),
            "modeNote": doc.get("modeNote", ""),
            "budget": doc.get("budget") or {},
            "picks": list(doc.get("picks") or []),
            "excluded": list(doc.get("excluded") or []),
        }
    }


def resolve_battle_view(
    doc: dict[str, Any] | None,
    *,
    view_mode: str | None = None,
    active_strategy_id: str,
) -> dict[str, Any]:
    """Build zero-latency strategy summary cards and the active view (ALL or single strategy)."""
    raw_mode = str(view_mode or "ALL").upper().strip()
    mode_key = raw_mode if (raw_mode == "ALL" or raw_mode in STRATEGY_PROFILES) else "ALL"
    plans_map = extract_plans_map(doc, fallback_strategy_id=active_strategy_id)

    all_picks: list[dict[str, Any]] = []
    all_excluded: list[dict[str, str]] = []
    strategy_cards: list[dict[str, Any]] = []
    strategies_with_picks = 0

    for sp in list_strategy_profiles(active_strategy_id):
        sid = sp["id"]
        plan = plans_map.get(sid)
        card = dict(sp)
        card["selected"] = mode_key == sid
        if plan is None:
            card.update(
                {
                    "hasData": False,
                    "mode": "",
                    "picksCount": 0,
                    "pickSymbols": [],
                    "statusLabel": "未扫描",
                    "statusTone": "muted",
                }
            )
        else:
            picks = list(plan.get("picks") or [])
            p_mode = str(plan.get("mode") or "")
            syms = [str(p.get("symbol", "")).upper() for p in picks if p.get("symbol")]
            if picks:
                strategies_with_picks += 1
                s_label, s_tone = f"{len(picks)} 只可买", "green"
            elif p_mode == "DEFENSE_LOCKED":
                s_label, s_tone = "防御锁定", "red"
            else:
                s_label, s_tone = "无符合个股", "muted"
            card.update(
                {
                    "hasData": True,
                    "mode": p_mode,
                    "picksCount": len(picks),
                    "pickSymbols": syms,
                    "statusLabel": s_label,
                    "statusTone": s_tone,
                }
            )
            for p in picks:
                pc = dict(p)
                pc.setdefault("strategyProfile", sid)
                pc.setdefault("strategyShortName", sp["shortName"])
                all_picks.append(pc)
            for ex in plan.get("excluded") or []:
                all_excluded.append(
                    {
                        "symbol": str(ex.get("symbol", "")),
                        "reason": f"[{sp['shortName']}] {ex.get('reason', '')}",
                    }
                )
        strategy_cards.append(card)

    view_doc: dict[str, Any] | None = None
    if isinstance(doc, dict):
        view_doc = dict(doc)
        if mode_key == "ALL":
            active_plan = plans_map.get(active_strategy_id) or next(iter(plans_map.values()), {})
            all_locked = bool(plans_map) and all(p.get("mode") == "DEFENSE_LOCKED" for p in plans_map.values())
            if all_picks:
                agg_mode = "ACTIVE_HUNT"
                uniq_syms = len({str(p.get("symbol", "")).upper() for p in all_picks})
                agg_note = f"今日 {strategies_with_picks}/{len(plans_map)} 套策略出信号，共 {len(all_picks)} 条候选（{uniq_syms} 只不重复标的）；点击上方策略卡片可秒切单策略视图。"
            elif all_locked:
                agg_mode = "DEFENSE_LOCKED"
                agg_note = "今日全部策略均处于防御锁定状态，暂不开新仓。"
            else:
                agg_mode = "NO_QUALIFIED_SETUP"
                agg_note = f"今日 {len(plans_map)} 套策略均无符合高确定性标准的标的，宁缺毋滥、空仓等待。"
            view_doc.update(
                {
                    "strategyProfile": "ALL",
                    "strategyName": "全部策略信号汇总",
                    "mode": agg_mode,
                    "modeNote": agg_note,
                    "budget": active_plan.get("budget") or doc.get("budget") or {},
                    "picks": all_picks,
                    "excluded": all_excluded,
                }
            )
        else:
            plan = plans_map.get(mode_key)
            prof = get_strategy_profile(mode_key)
            if plan is not None:
                tagged_picks = []
                for p in plan.get("picks") or []:
                    pc = dict(p)
                    pc.setdefault("strategyProfile", mode_key)
                    pc.setdefault("strategyShortName", prof["shortName"])
                    tagged_picks.append(pc)
                view_doc.update(
                    {
                        "strategyProfile": mode_key,
                        "strategyName": plan.get("strategyName") or prof["name"],
                        "mode": plan.get("mode", "NO_QUALIFIED_SETUP"),
                        "modeNote": plan.get("modeNote", ""),
                        "budget": plan.get("budget") or doc.get("budget") or {},
                        "picks": tagged_picks,
                        "excluded": list(plan.get("excluded") or []),
                    }
                )
            else:
                view_doc.update(
                    {
                        "strategyProfile": mode_key,
                        "strategyName": prof["name"],
                        "mode": "NO_QUALIFIED_SETUP",
                        "modeNote": f"该历史作战日仅保存了旧版单策略数据（不含 {prof['name']}），点击「生成/重算作战单」即可生成最新多策略视图。",
                        "picks": [],
                        "excluded": [],
                    }
                )

    return {
        "view_mode": mode_key,
        "view_doc": view_doc,
        "strategy_cards": strategy_cards,
        "total_signals": len(all_picks),
        "strategies_with_picks": strategies_with_picks,
    }
