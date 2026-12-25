"""Portal ViewModel builders and unified dark financial terminal CSS."""

from __future__ import annotations

from typing import Any

from usstock.core.db import recent_job_runs
from usstock.core.io import BACKTEST_DIR, BATTLE_DIR, DAILY_DIR, DATA_DIR, PREMARKET_DIR, WEEKLY_DIR, list_json_dates, read_json
from usstock.core.secrets_store import list_settings_view
from usstock.domain.analytics import build_journal_analytics, build_universe_enriched, get_market_status, load_watchlist
from usstock.domain.backtest import battle_execution_summary, summarize_backtest
from usstock.domain.battle import load_battle_plan
from usstock.domain.battle_views import resolve_battle_view
from usstock.domain.broker import list_broker_adapters
from usstock.domain.journal import load_journal_lots, summarize_journal
from usstock.domain.positions import load_positions_config
from usstock.domain.strategies import get_strategy_profile, list_strategy_profiles
from usstock.domain.universe import build_stock_themes_map, load_themes_config
from usstock.portal import styles, templating

NAV_ITEMS = [
    {"id": "home", "label": "总览", "href": "/"},
    {"id": "battle", "label": "今日作战", "href": "/battle"},
    {"id": "review", "label": "盘面复盘", "href": "/daily"},
    {"id": "desk", "label": "交易台账", "href": "/positions"},
    {"id": "research", "label": "选股与回测", "href": "/universe"},
    {"id": "system", "label": "系统", "href": "/health"},
]

SUB_NAV_GROUPS: dict[str, list[dict[str, str]]] = {
    "review": [
        {"id": "daily", "label": "日复盘", "href": "/daily"},
        {"id": "premarket", "label": "盘前雷达", "href": "/premarket"},
        {"id": "weekly", "label": "周复盘", "href": "/weekly"},
    ],
    "research": [
        {"id": "universe", "label": "Top 100 护城河池", "href": "/universe"},
        {"id": "backtest", "label": "路径回测台账", "href": "/backtest"},
    ],
    "system": [
        {"id": "health", "label": "作业健康与审计", "href": "/health"},
        {"id": "settings", "label": "密钥与飞书告警", "href": "/settings"},
    ],
}

COMMON_CSS = styles.TERMINAL_CSS


def base_ctx(active_nav: str, title: str, *, active_sub: str = "", auth_enabled: bool = False) -> dict[str, Any]:
    return {
        "title": title,
        "active_nav": active_nav,
        "active_sub": active_sub,
        "nav_items": NAV_ITEMS,
        "sub_nav_items": SUB_NAV_GROUPS.get(active_nav, []),
        "common_css": COMMON_CSS,
        "auth_enabled": auth_enabled,
        "market_status": get_market_status(),
    }


def _enrich_positions(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], float, float, float, dict[str, float], list[str]]:
    equity = float(cfg.get("accountEquity", 100000.0) or 100000.0)
    max_heat = float(cfg.get("maxOpenHeatPct", 3.0) or 3.0)
    max_theme_heat = float(cfg.get("maxThemeHeatPct", 1.5) or 1.5)
    lock_r = float(cfg.get("lockProfitR", 2.0) or 2.0)
    themes_map = build_stock_themes_map(load_themes_config())
    open_heat = 0.0
    theme_dollars: dict[str, float] = {}
    enriched: list[dict[str, Any]] = []
    for p in cfg.get("positions") or []:
        sym = str(p.get("symbol", "")).upper()
        shares = float(p.get("shares", 0))
        entry = float(p.get("entryPrice", 0))
        stop = float(p.get("stopPrice", 0))
        init_stop = float(p.get("initialStop") or (stop if stop < entry else round(entry * 0.965, 2)))
        is_free = stop >= entry > 0
        risk_dollars = max(0.0, (entry - stop) * shares) if not is_free else 0.0
        risk_pct = (risk_dollars / equity * 100.0) if (equity > 0 and not is_free) else 0.0
        open_heat += risk_pct
        sym_themes = themes_map.get(sym, [])
        if not is_free and risk_dollars > 0:
            for th in dict.fromkeys(sym_themes[:2]):
                theme_dollars[th] = theme_dollars.get(th, 0.0) + risk_dollars
        unit_r = abs(entry - init_stop) if abs(entry - init_stop) > 1e-6 else (entry * 0.035)
        sell_half = max(1, int(shares) // 2) if shares >= 2 else round(shares / 2.0, 4)
        enriched.append(
            {
                "symbol": sym,
                "themes": sym_themes[:2],
                "shares": int(round(shares)) if abs(shares - round(shares)) < 1e-4 else round(shares, 4),
                "sellHalf": int(round(sell_half)) if abs(sell_half - round(sell_half)) < 1e-4 else round(sell_half, 4),
                "entryPrice": entry,
                "stopPrice": stop,
                "initialStop": round(init_stop, 2),
                "isFree": is_free,
                "riskPct": round(risk_pct, 2),
                "target2R": round(entry + lock_r * unit_r, 2) if not is_free else None,
                "note": p.get("note") or p.get("notes") or "",
            }
        )
    theme_heat_map = {th: round((d / equity * 100.0) if equity > 0 else 0.0, 2) for th, d in sorted(theme_dollars.items())}
    blocked_themes = sorted(th for th, hp in theme_heat_map.items() if hp >= max_theme_heat)
    heat_pct = min(100.0, (open_heat / max_heat * 100.0) if max_heat > 0 else 0.0)
    return enriched, round(open_heat, 2), max_heat, heat_pct, theme_heat_map, blocked_themes


def load_daily_doc(date: str | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    dates = list_json_dates(DAILY_DIR)
    if not dates:
        return None, []
    target = date if (date and date in dates) else dates[0]
    return read_json(DAILY_DIR / f"{target}.json"), dates


def build_home_context(*, auth_enabled: bool = False) -> dict[str, Any]:
    dates = list_json_dates(DAILY_DIR)
    latest_doc = read_json(DAILY_DIR / f"{dates[0]}.json") if dates else None
    history_rows = []
    for d in dates[:12]:
        doc = read_json(DAILY_DIR / f"{d}.json") or {}
        reg = doc.get("regime") or {}
        bmap = {b.get("symbol"): b for b in doc.get("benchmarks", [])}
        t1 = [m.get("theme", "") for m in doc.get("mainlines", []) if m.get("tier") == "T1"]
        history_rows.append(
            {
                "date": d,
                "status": reg.get("status", "—"),
                "label": reg.get("label", "—"),
                "spy1d": (bmap.get("SPY") or {}).get("pct1d"),
                "qqq1d": (bmap.get("QQQ") or {}).get("pct1d"),
                "vix": reg.get("vix"),
                "breadth20": reg.get("breadthAbove20Pct"),
                "t1": " / ".join(t1[:3]) or "—",
                "summary": (doc.get("conclusion") or {}).get("summary", ""),
            }
        )
    positions = load_positions_config()
    enriched_pos, open_heat, max_heat, heat_pct, theme_heat_map, blocked_themes = _enrich_positions(positions)
    universe = read_json(DATA_DIR / "active_top100.json", default={}) or {}
    backtest = read_json(BACKTEST_DIR / "history.json", default={}) or {}
    premarket_dates = list_json_dates(PREMARKET_DIR)
    weekly_dates = list_json_dates(WEEKLY_DIR)
    latest_battle, _ = load_battle_plan()
    latest_pm_doc = read_json(PREMARKET_DIR / f"{premarket_dates[0]}.json") if premarket_dates else None
    ctx = base_ctx("home", "总览", auth_enabled=auth_enabled)
    ctx.update(
        {
            "latest_doc": latest_doc,
            "latest_battle": latest_battle,
            "latest_pm_alerts": len((latest_pm_doc or {}).get("alerts") or []),
            "daily_count": len(dates),
            "history_rows": history_rows,
            "positions_cfg": positions,
            "positions_preview": enriched_pos,
            "open_heat": open_heat,
            "max_heat": max_heat,
            "heat_pct": heat_pct,
            "theme_heat_map": theme_heat_map,
            "blocked_themes": blocked_themes,
            "pos_count": len(enriched_pos),
            "focus_preview": (latest_doc.get("focusList") or [])[:6] if latest_doc else [],
            "opening_order": ((latest_doc.get("nextDayPlan") or {}).get("openingOrder") or []) if latest_doc else [],
            "universe_count": len(universe.get("stocks", [])),
            "universe_updated": universe.get("updated_at", "—"),
            "backtest_count": len(backtest.get("records", [])),
            "latest_premarket": premarket_dates[0] if premarket_dates else None,
            "latest_weekly": weekly_dates[0] if weekly_dates else None,
            "watchlist": load_watchlist()[:12],
        }
    )
    return ctx


def build_daily_context(date: str | None = None, *, auth_enabled: bool = False) -> dict[str, Any]:
    doc, dates = load_daily_doc(date)
    ctx = base_ctx("review", f"日复盘 · {doc['date']}" if doc else "日复盘", active_sub="daily", auth_enabled=auth_enabled)
    ctx.update({"doc": doc, "all_dates": dates})
    return ctx


def build_battle_context(
    date: str | None = None,
    *,
    strategy: str | None = None,
    auth_enabled: bool = False,
    flash: str = "",
) -> dict[str, Any]:
    raw_doc, dates = load_battle_plan(date)
    selected = raw_doc["date"] if raw_doc else (dates[0] if dates else None)
    pos_cfg = load_positions_config()
    active_strategy = get_strategy_profile(pos_cfg.get("strategyProfile"))
    resolved = resolve_battle_view(raw_doc, view_mode=strategy, active_strategy_id=active_strategy["id"])
    ctx = base_ctx("battle", f"今日作战 · {selected}" if selected else "今日作战", auth_enabled=auth_enabled)
    ctx.update(
        {
            "doc": resolved["view_doc"],
            "all_dates": dates,
            "selected_date": selected,
            "brokers": list_broker_adapters(),
            "strategies": resolved["strategy_cards"],
            "active_strategy": active_strategy,
            "view_mode": resolved["view_mode"],
            "total_signals": resolved["total_signals"],
            "strategies_with_picks": resolved["strategies_with_picks"],
            "flash": flash,
        }
    )
    return ctx


def build_positions_context(*, auth_enabled: bool = False, flash: str = "", active_tab: str = "positions") -> dict[str, Any]:
    cfg = load_positions_config()
    enriched, open_heat, max_heat, heat_pct, theme_heat_map, blocked_themes = _enrich_positions(cfg)
    tab = active_tab if active_tab in ("positions", "journal") else "positions"
    journal_summary = summarize_journal(load_journal_lots())
    ctx = base_ctx("desk", "交易台账 · 持仓与实盘", auth_enabled=auth_enabled)
    ctx.update(
        {
            "cfg": cfg,
            "positions": enriched,
            "open_heat": open_heat,
            "max_heat": max_heat,
            "heat_pct": heat_pct,
            "theme_heat_map": theme_heat_map,
            "blocked_themes": blocked_themes,
            "journal": journal_summary,
            "journal_analytics": build_journal_analytics(),
            "strategies": list_strategy_profiles(cfg.get("strategyProfile")),
            "active_strategy": get_strategy_profile(cfg.get("strategyProfile")),
            "active_tab": tab,
            "flash": flash,
        }
    )
    return ctx


def build_premarket_context(date: str | None = None, *, auth_enabled: bool = False) -> dict[str, Any]:
    dates = list_json_dates(PREMARKET_DIR)
    target = date if (date and date in dates) else (dates[0] if dates else None)
    doc = read_json(PREMARKET_DIR / f"{target}.json") if target else None
    ctx = base_ctx("review", f"盘前雷达 · {target}" if target else "盘前雷达", active_sub="premarket", auth_enabled=auth_enabled)
    ctx.update({"doc": doc, "all_dates": dates, "selected_date": target})
    return ctx


def build_weekly_context(date: str | None = None, *, auth_enabled: bool = False) -> dict[str, Any]:
    dates = list_json_dates(WEEKLY_DIR)
    target = date if (date and date in dates) else (dates[0] if dates else None)
    doc = read_json(WEEKLY_DIR / f"{target}.json") if target else None
    ctx = base_ctx("review", f"周复盘 · {target}" if target else "周复盘", active_sub="weekly", auth_enabled=auth_enabled)
    ctx.update({"doc": doc, "all_dates": dates, "selected_date": target})
    return ctx


def build_universe_context(*, auth_enabled: bool = False) -> dict[str, Any]:
    uni = build_universe_enriched()
    themes_cfg = load_themes_config()
    ctx = base_ctx("research", "Top 100 护城河池", active_sub="universe", auth_enabled=auth_enabled)
    ctx.update({"meta": uni, "stocks": uni["stocks"], "theme_names": sorted(themes_cfg.keys())})
    return ctx


def build_backtest_context(*, auth_enabled: bool = False) -> dict[str, Any]:
    bt = read_json(BACKTEST_DIR / "history.json", default={}) or {}
    records = list(reversed(bt.get("records") or []))
    stats = summarize_backtest(records, updated_at=str(bt.get("updated_at", "—")))
    battle_stats = battle_execution_summary()
    ctx = base_ctx("research", "回测台账", active_sub="backtest", auth_enabled=auth_enabled)
    ctx.update({"records": records, "stats": stats, "battle_stats": battle_stats})
    return ctx


def build_journal_context(*, auth_enabled: bool = False, flash: str = "") -> dict[str, Any]:
    return build_positions_context(auth_enabled=auth_enabled, flash=flash, active_tab="journal")


def build_health_context(*, auth_enabled: bool = False) -> dict[str, Any]:
    runs = recent_job_runs(limit=30)
    failed = [r for r in runs if r.get("status") == "failed"]
    ctx = base_ctx("system", "作业健康与审计", active_sub="health", auth_enabled=auth_enabled)
    ctx.update(
        {
            "runs": runs,
            "failed_count": len(failed),
            "daily_count": len(list_json_dates(DAILY_DIR)),
            "battle_count": len(list_json_dates(BATTLE_DIR)),
            "premarket_count": len(list_json_dates(PREMARKET_DIR)),
            "weekly_count": len(list_json_dates(WEEKLY_DIR)),
        }
    )
    return ctx


def build_settings_context(*, auth_enabled: bool = False, flash: str = "") -> dict[str, Any]:
    ctx = base_ctx("system", "密钥与告警设置", active_sub="settings", auth_enabled=auth_enabled)
    ctx.update({"rows": list_settings_view(), "flash": flash})
    return ctx


def render_page(template: str, context: dict[str, Any]) -> str:
    return templating.render(template, **context)
