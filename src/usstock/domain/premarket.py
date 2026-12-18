"""US Premarket Fast Briefing: Open Positions Check, Index Futures, Focus List, and True-Volume EP Radar."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from usstock.core.io import DAILY_DIR, PREMARKET_DIR, atomic_write_json, read_json
from usstock.domain.positions import load_positions_config
from usstock.domain.universe import build_stock_themes_map, load_active_universe, load_themes_config
from usstock.market.calendar import NY_TZ
from usstock.market.quotes import fetch_latest_move

FUTURES_MAP: dict[str, str] = {
    "ES=F": "标普500期货",
    "NQ=F": "纳斯达克100期货",
    "RTY=F": "罗素2000期货",
    "^VIX": "恐慌指数 VIX",
    "^TNX": "10年美债收益率",
    "CL=F": "WTI 原油",
    "GC=F": "COMEX 黄金",
    "BTC-USD": "比特币 BTC",
}


def _load_latest_closing_daily() -> dict[str, Any] | None:
    if not DAILY_DIR.exists():
        return None
    for p in reversed(sorted(DAILY_DIR.glob("*.json"))):
        doc = read_json(p)
        if isinstance(doc, dict) and doc.get("mode") == "closing":
            return doc
    return None


def run_premarket_scan(*, save: bool = True) -> dict[str, Any]:
    """Run premarket scan anchored to 16:00 ET regular close, optionally saving data/premarket/YYYY-MM-DD.json."""
    now_ny = datetime.now(NY_TZ)
    as_of_date = now_ny.strftime("%Y-%m-%d")
    pos_cfg = load_positions_config()
    positions_raw = pos_cfg.get("positions", [])
    lock_r = float(pos_cfg.get("lockProfitR", 2.0))

    latest_daily = _load_latest_closing_daily()
    focus_items = (latest_daily or {}).get("focusList", [])
    focus_syms = [str(f["symbol"]).upper() for f in focus_items]
    pos_syms = [str(p["symbol"]).upper() for p in positions_raw]
    universe_tickers, _ = load_active_universe()
    themes_map = build_stock_themes_map(load_themes_config())

    fut_moves = fetch_latest_move(list(FUTURES_MAP.keys()), is_equity=False)
    eq_syms = list(dict.fromkeys(pos_syms + focus_syms + universe_tickers))
    eq_moves = fetch_latest_move(eq_syms, is_equity=True)

    futures_out = [
        {
            "symbol": sym,
            "label": label,
            "price": (fut_moves.get(sym) or {}).get("price"),
            "pct": (fut_moves.get(sym) or {}).get("chg_pct"),
            "ts": (fut_moves.get(sym) or {}).get("ts", ""),
        }
        for sym, label in FUTURES_MAP.items()
    ]

    alerts: list[str] = []
    positions_out: list[dict[str, Any]] = []
    for p in positions_raw:
        sym = str(p["symbol"]).upper()
        mv = eq_moves.get(sym) or {}
        price = mv.get("price")
        ref_close = mv.get("ref_close")
        gap_pct = mv.get("chg_pct")
        entry = float(p["entryPrice"])
        stop = float(p["stopPrice"])
        init_stop = float(p.get("initialStop") or (stop if stop < entry else entry * 0.965))
        unit_r = max(0.01, abs(entry - init_stop))
        target_2r = round(entry + lock_r * unit_r, 2)
        alert = "正常"
        if price is not None:
            gap_str = f" ({gap_pct:+.1f}%)" if gap_pct is not None else ""
            if price <= stop:
                alert = f"🔴 盘前跌破止损 (${stop:.2f})，开盘严守止损纪律！"
                alerts.append(f"⚠️ 持仓破位 {sym}: 盘前 ${price:.2f} ≤ 止损 ${stop:.2f}{gap_str}")
            elif stop < entry and price >= target_2r:
                alert = f"🎯 盘前触及 +{lock_r:.1f}R (${target_2r:.2f})，开盘可减半锁利并推保本！"
                alerts.append(f"🎯 持仓达标 {sym}: 盘前 ${price:.2f} ≥ +2.0R (${target_2r:.2f})，准备减半推保本")
        positions_out.append(
            {
                "symbol": sym,
                "regularClose": ref_close,
                "premarketPrice": price,
                "gapPct": gap_pct,
                "stopPrice": stop,
                "alert": alert,
            }
        )

    focus_out: list[dict[str, Any]] = []
    for f in focus_items:
        sym = str(f["symbol"]).upper()
        mv = eq_moves.get(sym) or {}
        gap = mv.get("chg_pct") or 0.0
        note = "大幅高开勿追高" if gap >= 3.5 else ("低开转弱观望" if gap <= -2.0 else "平开/温和承接，按计划挂单")
        focus_out.append(
            {
                "symbol": sym,
                "regularClose": mv.get("ref_close"),
                "premarketPrice": mv.get("price"),
                "gapPct": mv.get("chg_pct"),
                "extVol": mv.get("ext_vol"),
                "note": note,
            }
        )

    ep_radar: list[dict[str, Any]] = []
    for sym in universe_tickers:
        mv = eq_moves.get(sym)
        if not mv:
            continue
        if abs(mv["chg_pct"]) >= 4.0 and mv["ext_vol"] >= 10000:
            th = " / ".join(themes_map.get(sym, [])[:2]) or "核心池"
            ep_radar.append(
                {
                    "symbol": sym,
                    "regularClose": mv["ref_close"],
                    "premarketPrice": mv["price"],
                    "gapPct": mv["chg_pct"],
                    "extVol": mv["ext_vol"],
                    "catalyst": f"{th} · 真量跳空，请核实隔夜财报/消息",
                }
            )
    ep_radar.sort(key=lambda x: abs(x["gapPct"]), reverse=True)
    for ep in ep_radar[:3]:
        alerts.append(f"⚡ EP 雷达 {ep['symbol']}: 盘前 {ep['gapPct']:+.1f}% (量 {ep['extVol']:,})")

    doc = {
        "date": as_of_date,
        "generatedAt": now_ny.strftime("%Y-%m-%d %H:%M ET"),
        "futures": futures_out,
        "positions": positions_out,
        "focusCheck": focus_out,
        "epRadar": ep_radar[:15],
        "alerts": alerts,
    }
    if save:
        atomic_write_json(PREMARKET_DIR / f"{as_of_date}.json", doc)
    return doc
