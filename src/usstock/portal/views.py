"""Portal ViewModel builders and unified dark financial terminal CSS."""

from __future__ import annotations

from typing import Any

from usstock.core.db import recent_job_runs
from usstock.core.io import BACKTEST_DIR, BATTLE_DIR, DAILY_DIR, DATA_DIR, PREMARKET_DIR, WEEKLY_DIR, list_json_dates, read_json
from usstock.core.secrets_store import list_settings_view
from usstock.domain.battle import load_battle_plan
from usstock.domain.broker import list_broker_adapters
from usstock.domain.journal import load_journal_lots, summarize_journal
from usstock.domain.positions import load_positions_config
from usstock.domain.universe import load_themes_config
from usstock.portal import templating, ui_tokens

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

COMMON_CSS = (
    ui_tokens.ROOT_CSS
    + """
* { box-sizing: border-box; margin: 0; padding: 0; }
html { overflow-y: scroll; scroll-behavior: smooth; -webkit-text-size-adjust: 100%; }
body {
  background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 13.5px; line-height: 1.55; min-height: 100vh; overflow-x: hidden;
}
.topbar-wrap { position: sticky; top: 0; z-index: 50; background: var(--panel); border-bottom: 1px solid var(--border); }
.topnav { max-width: 1460px; margin: 0 auto; padding: 9px 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.nav-brand { color: var(--text); text-decoration: none; font-size: 16px; font-weight: 800; flex-shrink: 0; padding: 4px 12px 4px 0; border-right: 1px solid var(--border); }
.nav-brand span { color: var(--blue); }
.nav-links { display: flex; align-items: center; gap: 4px; flex: 1; overflow-x: auto; scrollbar-width: none; }
.nav-links::-webkit-scrollbar { display: none; }
.nav-links a { color: var(--muted); text-decoration: none; font-size: 13px; font-weight: 700; padding: 6px 11px; border-radius: 8px; white-space: nowrap; display: inline-flex; align-items: center; transition: color .12s, background .12s; }
.nav-links a:hover { color: var(--text); background: var(--panel2); }
.nav-links a.active { color: var(--bg); background: var(--blue); }
.nav-links a.nav-alert { color: var(--red); }
.nav-links a.active.nav-alert { color: #fff; background: var(--red); }
.nav-search { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
.nav-search input { width: 120px; padding: 5px 9px; font-size: 12.5px; border-radius: 7px; background: var(--bg); border: 1px solid var(--border); color: var(--text); outline: none; text-transform: uppercase; }
.nav-search input:focus { border-color: var(--blue); width: 150px; }
.page-wrap { max-width: 1460px; margin: 0 auto; padding: 20px 20px 60px; }
header.page-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--border); margin-bottom: 18px; }
h1 { font-size: 21px; font-weight: 700; letter-spacing: -0.2px; }
.subtitle { color: var(--muted); font-size: 12.5px; margin-top: 4px; }
.hdr-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.regime-pill { padding: 5px 13px; border-radius: 999px; font-weight: 700; font-size: 12.5px; }
.regime-green { background: var(--green-bg); color: var(--green); border: 1px solid rgba(34,197,94,0.4); }
.regime-yellow { background: var(--amber-bg); color: var(--amber); border: 1px solid rgba(245,158,11,0.4); }
.regime-red { background: var(--red-bg); color: var(--red); border: 1px solid rgba(239,68,68,0.4); }
.sel, .inp { background: var(--panel2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 6px 10px; font-size: 13px; outline: none; }
.sel:focus, .inp:focus { border-color: var(--blue); }
.btn { background: var(--blue); color: var(--bg); border: 1px solid var(--blue); padding: 6px 13px; border-radius: 8px; font-weight: 700; font-size: 12.5px; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; }
.btn:hover { opacity: 0.9; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-alt { background: var(--panel2); color: var(--text); border: 1px solid var(--border); }
.btn-alt:hover { border-color: var(--blue); color: var(--blue); opacity: 1; }
.btn-danger { background: var(--red-bg); color: var(--red); border: 1px solid rgba(239,68,68,0.4); }
.stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 18px; }
.stat-card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 13px 15px; }
.stat-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 5px; }
.stat-label { font-size: 12.5px; font-weight: 600; color: var(--muted); }
.stat-sub { font-size: 11.5px; color: var(--muted); }
.stat-val { font-size: 20px; font-weight: 700; margin-bottom: 4px; font-variant-numeric: tabular-nums; }
.stat-delta { font-size: 13.5px; font-weight: 600; margin-left: 6px; }
.stat-meta { font-size: 12px; color: var(--muted); }
.callouts { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; margin-bottom: 18px; }
.callout { background: var(--panel); border-radius: 10px; padding: 11px 14px; border: 1px solid var(--border); border-left: 4px solid var(--blue); }
.callout-danger { border-left-color: var(--red); }
.callout-warning { border-left-color: var(--amber); }
.callout-success { border-left-color: var(--green); }
.callout-title { font-weight: 700; font-size: 13px; margin-bottom: 3px; }
.callout-body { font-size: 12.5px; color: #d1d5db; }
section.card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; }
section.port-sec { border-color: rgba(56,189,248,0.45); }
h2 { font-size: 15.5px; margin-bottom: 12px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
.hint { font-size: 12px; color: var(--muted); font-weight: 400; }
.heat-bar-box { background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin-bottom: 12px; }
.heat-meta { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; font-size: 12.5px; margin-bottom: 6px; }
.heat-track { width: 100%; height: 8px; background: var(--bg); border-radius: 999px; overflow: hidden; }
.heat-fill { height: 100%; border-radius: 999px; transition: width 0.25s; }
.bar-green { background: var(--green); }
.bar-amber { background: var(--amber); }
.bar-red { background: var(--red); }
.tbl-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
th { color: var(--muted); font-weight: 600; font-size: 12px; white-space: nowrap; background: var(--panel2); }
td.wrap { min-width: 190px; max-width: 380px; }
.sub-line { font-size: 11px; color: var(--muted); margin-top: 2px; }
.warn-line { font-size: 12px; color: var(--amber); margin-top: 4px; }
.pos { color: var(--green); font-weight: 600; }
.neg { color: var(--red); font-weight: 600; }
.warn { color: var(--amber); font-weight: 600; }
.neu, .muted { color: var(--muted); }
.badge { display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; white-space: nowrap; }
.badge-green { background: var(--green-bg); color: var(--green); }
.badge-red { background: var(--red-bg); color: var(--red); }
.badge-amber { background: var(--amber-bg); color: var(--amber); }
.badge-orange { background: var(--orange-bg); color: var(--orange); }
.badge-blue { background: var(--blue-bg); color: var(--blue); }
.badge-purple { background: var(--purple-bg); color: var(--purple); }
.badge-gray { background: rgba(156,163,175,0.15); color: #d1d5db; }
.tag { display: inline-block; background: var(--panel2); border: 1px solid var(--border); padding: 2px 6px; border-radius: 5px; font-size: 11px; margin: 0 3px 3px 0; color: var(--blue); }
.ticker { display: inline-block; background: rgba(56,189,248,0.10); border: 1px solid rgba(56,189,248,0.28); color: #e0f2fe; padding: 2px 7px; border-radius: 6px; font-weight: 700; font-size: 12px; cursor: pointer; margin: 0 3px 3px 0; transition: all 0.15s; }
.ticker:hover { background: rgba(56,189,248,0.25); }
.ticker.active-hl { background: var(--blue); color: var(--bg); box-shadow: 0 0 0 3px var(--hl); }
.tos-box { margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--border); }
.tos-code { display: inline-block; background: var(--bg); color: #7dd3fc; border: 1px solid var(--border); border-radius: 5px; padding: 2px 6px; font-size: 11.5px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all; }
.btn-row { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }
.copy-btn { background: var(--blue-bg); color: var(--blue); border: 1px solid rgba(56,189,248,0.35); border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 600; cursor: pointer; }
.copy-btn:hover { background: rgba(56,189,248,0.28); }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(440px, 100%), 1fr)); gap: 16px; }
.avoid-card { background: rgba(239,68,68,0.08); border: 1px solid rgba(239,68,68,0.3); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
.avoid-body { font-size: 13px; color: #fecaca; margin-top: 4px; }
.empty-box { font-size: 13px; color: var(--muted); padding: 10px 2px; }
.toast { position: fixed; bottom: 24px; right: 24px; background: #0284c7; color: #fff; padding: 8px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 600; opacity: 0; pointer-events: none; transition: opacity 0.2s; z-index: 1200; }
.toast.show { opacity: 1; }
ol, ul { margin: 6px 0 0 18px; font-size: 13px; }
li { margin-bottom: 5px; }
.form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; align-items: end; }
.field label { display: block; font-size: 11.5px; color: var(--muted); margin-bottom: 4px; }
.field input, .field select { width: 100%; }
footer.foot { text-align: center; color: var(--muted); font-size: 12px; margin-top: 22px; }
/* Stock Deep-Dive Drawer */
.drawer-mask { position: fixed; inset: 0; background: rgba(0,0,0,0.55); z-index: 900; display: none; }
.drawer-mask.open { display: block; }
.drawer { position: fixed; top: 0; right: -540px; width: min(520px, 95vw); height: 100vh; background: var(--panel); border-left: 1px solid var(--border); z-index: 950; transition: right 0.22s ease; display: flex; flex-direction: column; }
.drawer.open { right: 0; }
.drawer-head { padding: 14px 18px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
.drawer-body { padding: 16px 18px 40px; overflow-y: auto; flex: 1; }
/* Tabs & Sub-navigation */
.tabs { display: flex; gap: 6px; border-bottom: 1px solid var(--border); margin-bottom: 16px; overflow-x: auto; scrollbar-width: none; }
.tabs::-webkit-scrollbar { display: none; }
.tab-btn, a.tab-link { background: transparent; color: var(--muted); border: 0; border-bottom: 2px solid transparent; padding: 8px 14px; font-size: 13.5px; font-weight: 700; cursor: pointer; text-decoration: none; white-space: nowrap; transition: color .12s, border-color .12s; }
.tab-btn:hover, a.tab-link:hover { color: var(--text); }
.tab-btn.active, a.tab-link.active { color: var(--blue); border-bottom-color: var(--blue); }
.tab-pane { display: none; }
.tab-pane.active { display: block; }
/* Quick-jump anchors */
.anchor-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 16px; padding: 8px 12px; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; }
.anchor-label { font-size: 12px; color: var(--muted); font-weight: 600; margin-right: 4px; }
.anchor-pill { display: inline-flex; align-items: center; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; color: var(--muted); background: var(--panel2); border: 1px solid var(--border); text-decoration: none; transition: color .12s, border-color .12s; }
.anchor-pill:hover { color: var(--blue); border-color: var(--blue); }
/* Collapsible panels */
details.fold-card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; margin-bottom: 14px; }
details.fold-card > summary { list-style: none; cursor: pointer; padding: 13px 18px; display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 14.5px; font-weight: 700; user-select: none; }
details.fold-card > summary::-webkit-details-marker { display: none; }
details.fold-card > summary .fold-left { display: inline-flex; align-items: center; gap: 8px; }
details.fold-card > summary .fold-arrow { display: inline-block; font-size: 11px; color: var(--muted); transition: transform .15s; }
details.fold-card[open] > summary .fold-arrow { transform: rotate(90deg); color: var(--blue); }
details.fold-card[open] > summary { border-bottom: 1px solid var(--border); }
details.fold-card .fold-body { padding: 14px 18px 16px; }
.scroll-target { scroll-margin-top: 68px; }
"""
)


def base_ctx(active_nav: str, title: str, *, active_sub: str = "", auth_enabled: bool = False) -> dict[str, Any]:
    return {
        "title": title,
        "active_nav": active_nav,
        "active_sub": active_sub,
        "nav_items": NAV_ITEMS,
        "sub_nav_items": SUB_NAV_GROUPS.get(active_nav, []),
        "common_css": COMMON_CSS,
        "auth_enabled": auth_enabled,
    }


def _enrich_positions(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], float, float, float]:
    equity = float(cfg.get("accountEquity", 100000.0) or 100000.0)
    max_heat = float(cfg.get("maxOpenHeatPct", 3.0) or 3.0)
    lock_r = float(cfg.get("lockProfitR", 2.0) or 2.0)
    open_heat = 0.0
    enriched: list[dict[str, Any]] = []
    for p in cfg.get("positions") or []:
        shares = float(p.get("shares", 0))
        entry = float(p.get("entryPrice", 0))
        stop = float(p.get("stopPrice", 0))
        is_free = stop >= entry > 0
        risk_pct = (max(0.0, (entry - stop) * shares) / equity * 100.0) if (equity > 0 and not is_free) else 0.0
        open_heat += risk_pct
        one_r = max(0.01, entry - stop) if not is_free else 0.0
        enriched.append(
            {
                "symbol": str(p.get("symbol", "")).upper(),
                "shares": shares,
                "entryPrice": entry,
                "stopPrice": stop,
                "isFree": is_free,
                "riskPct": round(risk_pct, 2),
                "target2R": round(entry + lock_r * one_r, 2) if one_r > 0 else None,
                "note": p.get("note") or p.get("notes") or "",
            }
        )
    heat_pct = min(100.0, (open_heat / max_heat * 100.0) if max_heat > 0 else 0.0)
    return enriched, round(open_heat, 2), max_heat, heat_pct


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
    enriched_pos, open_heat, max_heat, heat_pct = _enrich_positions(positions)
    universe = read_json(DATA_DIR / "active_top100.json", default={}) or {}
    backtest = read_json(BACKTEST_DIR / "history.json", default={}) or {}
    premarket_dates = list_json_dates(PREMARKET_DIR)
    weekly_dates = list_json_dates(WEEKLY_DIR)
    ctx = base_ctx("home", "总览", auth_enabled=auth_enabled)
    ctx.update(
        {
            "latest_doc": latest_doc,
            "daily_count": len(dates),
            "history_rows": history_rows,
            "positions_cfg": positions,
            "positions_preview": enriched_pos,
            "open_heat": open_heat,
            "max_heat": max_heat,
            "heat_pct": heat_pct,
            "pos_count": len(enriched_pos),
            "focus_preview": (latest_doc.get("focusList") or [])[:6] if latest_doc else [],
            "opening_order": ((latest_doc.get("nextDayPlan") or {}).get("openingOrder") or []) if latest_doc else [],
            "universe_count": len(universe.get("stocks", [])),
            "universe_updated": universe.get("updated_at", "—"),
            "backtest_count": len(backtest.get("records", [])),
            "latest_premarket": premarket_dates[0] if premarket_dates else None,
            "latest_weekly": weekly_dates[0] if weekly_dates else None,
        }
    )
    return ctx


def build_daily_context(date: str | None = None, *, auth_enabled: bool = False) -> dict[str, Any]:
    doc, dates = load_daily_doc(date)
    ctx = base_ctx("review", f"日复盘 · {doc['date']}" if doc else "日复盘", active_sub="daily", auth_enabled=auth_enabled)
    ctx.update({"doc": doc, "all_dates": dates})
    return ctx


def build_battle_context(date: str | None = None, *, auth_enabled: bool = False, flash: str = "") -> dict[str, Any]:
    doc, dates = load_battle_plan(date)
    selected = doc["date"] if doc else (dates[0] if dates else None)
    ctx = base_ctx("battle", f"今日作战 · {selected}" if selected else "今日作战", auth_enabled=auth_enabled)
    ctx.update(
        {
            "doc": doc,
            "all_dates": dates,
            "selected_date": selected,
            "brokers": list_broker_adapters(),
            "flash": flash,
        }
    )
    return ctx


def build_positions_context(*, auth_enabled: bool = False, flash: str = "", active_tab: str = "positions") -> dict[str, Any]:
    cfg = load_positions_config()
    enriched, open_heat, max_heat, heat_pct = _enrich_positions(cfg)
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
            "journal": journal_summary,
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
    uni = read_json(DATA_DIR / "active_top100.json", default={}) or {}
    themes_cfg = load_themes_config()
    sym_themes: dict[str, list[str]] = {}
    for tname, tickers in themes_cfg.items():
        for sym in tickers:
            sym_themes.setdefault(sym, []).append(tname)
    stocks = [dict(s, themes=sym_themes.get(str(s.get("symbol", "")).upper(), [])) for s in uni.get("stocks", [])]
    ctx = base_ctx("research", "Top 100 护城河池", active_sub="universe", auth_enabled=auth_enabled)
    ctx.update({"meta": uni, "stocks": stocks, "theme_names": sorted(themes_cfg.keys())})
    return ctx


def build_backtest_context(*, auth_enabled: bool = False) -> dict[str, Any]:
    bt = read_json(BACKTEST_DIR / "history.json", default={}) or {}
    records = list(reversed(bt.get("records") or []))
    settled = [r for r in records if r.get("verdict") not in (None, "", "待验证")]
    wins = [r for r in settled if r.get("verdict") in ("对了", "对了·避坑", "观察·走强")]
    free_rolls = [r for r in settled if r.get("free_roll_unlocked") is True]
    rs = [float(r["realized_r"]) for r in settled if r.get("realized_r") is not None]
    ctx = base_ctx("research", "回测台账", active_sub="backtest", auth_enabled=auth_enabled)
    ctx.update(
        {
            "records": records,
            "stats": {
                "total": len(records),
                "settled": len(settled),
                "win_rate": round(len(wins) / len(settled) * 100.0, 1) if settled else None,
                "free_roll_rate": round(len(free_rolls) / len(settled) * 100.0, 1) if settled else None,
                "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
                "updated_at": bt.get("updated_at", "—"),
            },
        }
    )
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
