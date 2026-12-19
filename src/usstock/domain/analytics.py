"""Terminal analytics: OHLCV chart payloads, RS percentiles, equity/drawdown curves, watchlist, market clock."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from usstock.core.io import DATA_DIR, atomic_write_json, file_lock, read_json
from usstock.domain.journal import aggregate_lots_by_trade, load_journal_lots
from usstock.domain.positions import load_positions_config
from usstock.domain.tos import build_tos_order_plan
from usstock.domain.universe import build_stock_themes_map, load_themes_config
from usstock.market.calendar import NY_TZ, is_us_trading_day, ny_now, ny_now_str
from usstock.market.indicators import add_indicators, find_anchor_avwaps
from usstock.market.quotes import fetch_ohlcv_batch

WATCHLIST_PATH = DATA_DIR / "watchlist.json"


def _next_bell(now: datetime) -> tuple[str, str, int]:
    """Return (phase_code, phase_label, seconds_to_next_transition) in America/New_York."""
    d, t = now.date(), now.time()
    trading = is_us_trading_day(d)
    if trading and time(9, 30) <= t < time(16, 0):
        target = datetime.combine(d, time(16, 0), tzinfo=NY_TZ)
        return "OPEN", "盘中交易", max(0, int((target - now).total_seconds()))
    if trading and time(4, 0) <= t < time(9, 30):
        target = datetime.combine(d, time(9, 30), tzinfo=NY_TZ)
        return "PRE", "盘前交易", max(0, int((target - now).total_seconds()))
    if trading and time(16, 0) <= t < time(20, 0):
        target = datetime.combine(d, time(20, 0), tzinfo=NY_TZ)
        return "AFTER", "盘后交易", max(0, int((target - now).total_seconds()))
    # Find next trading day 09:30 ET open
    nxt = d if (trading and t < time(4, 0)) else (d + timedelta(days=1))
    while not is_us_trading_day(nxt):
        nxt += timedelta(days=1)
    target = datetime.combine(nxt, time(9, 30), tzinfo=NY_TZ)
    return "CLOSED", "休市", max(0, int((target - now).total_seconds()))


def get_market_status(now_ny: datetime | None = None) -> dict[str, Any]:
    """Return live US market session status, ET clock, and countdown to next bell."""
    now = now_ny or ny_now()
    code, label, secs = _next_bell(now)
    hrs, rem = divmod(secs, 3600)
    mins, s = divmod(rem, 60)
    bell_lbl = "距收盘" if code == "OPEN" else ("距开盘" if code == "PRE" else ("距盘后收" if code == "AFTER" else "距下个开盘"))
    return {
        "phase": code,
        "label": label,
        "etTime": now.strftime("%Y-%m-%d %H:%M:%S ET"),
        "etShort": now.strftime("%H:%M ET"),
        "countdownLabel": bell_lbl,
        "countdown": f"{hrs:02d}:{mins:02d}:{s:02d}",
        "secondsToNext": secs,
        "isTradingDay": is_us_trading_day(now.date()),
    }


def load_watchlist(path: Path | None = None) -> list[dict[str, Any]]:
    doc = read_json(path or WATCHLIST_PATH, default={}) or {}
    items = doc.get("items")
    return list(items) if isinstance(items, list) else []


def toggle_watchlist_symbol(symbol: str, *, note: str = "", path: Path | None = None) -> dict[str, Any]:
    """Add or remove a symbol from the persistent user watchlist."""
    sym = symbol.upper().strip()
    if not sym:
        raise ValueError("股票代码不能为空")
    target = path or WATCHLIST_PATH
    with file_lock(target.with_suffix(".lock")):
        doc = read_json(target, default={}) or {}
        items = [x for x in (doc.get("items") or []) if isinstance(x, dict)]
        exists = any(str(x.get("symbol", "")).upper() == sym for x in items)
        if exists:
            items = [x for x in items if str(x.get("symbol", "")).upper() != sym]
            pinned = False
        else:
            items.insert(0, {"symbol": sym, "note": note.strip(), "addedAt": ny_now_str()})
            pinned = True
        payload = {"updatedAt": ny_now_str(), "items": items}
        atomic_write_json(target, payload)
        return {"symbol": sym, "pinned": pinned, "count": len(items), "items": items}


def build_chart_payload(
    symbol: str,
    *,
    bars: int = 120,
    ohlcv_override: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """Build structured candlestick + EMA/SMA + volume + AVWAP + position/level overlay JSON."""
    sym = symbol.upper().strip()
    n_bars = max(30, min(252, int(bars)))
    ohlcv = ohlcv_override if ohlcv_override is not None else fetch_ohlcv_batch(["SPY", sym], period="1y", interval="1d", use_cache=True, cache_tag="daily1y")
    df = ohlcv.get(sym)
    if df is None or len(df) < 25:
        raise ValueError(f"暂无 {sym} 足够日线数据（需 ≥25 个交易日）")

    d = add_indicators(df)
    spy_df = ohlcv.get("SPY")
    rs_ser = None
    if spy_df is not None and not spy_df.empty:
        aligned = pd.concat([d["Close"].rename("s"), spy_df["Close"].rename("m")], axis=1).dropna()
        if len(aligned) >= 5:
            raw_rs = aligned["s"] / aligned["m"]
            rs_ser = (raw_rs / float(raw_rs.iloc[0]) * 100.0).reindex(d.index)

    sub = d.tail(n_bars)
    candles: list[dict[str, Any]] = []
    for ts, row in sub.iterrows():
        def _opt(val: Any) -> float | None:
            return round(float(val), 2) if pd.notna(val) and np.isfinite(float(val)) else None

        rs_val = rs_ser.loc[ts] if (rs_ser is not None and ts in rs_ser.index) else None
        candles.append(
            {
                "t": ts.strftime("%Y-%m-%d"),
                "o": round(float(row["Open"]), 2),
                "h": round(float(row["High"]), 2),
                "l": round(float(row["Low"]), 2),
                "c": round(float(row["Close"]), 2),
                "v": int(row["Volume"]) if pd.notna(row["Volume"]) else 0,
                "e10": _opt(row["EMA10"]),
                "e20": _opt(row["EMA20"]),
                "s50": _opt(row["SMA50"]),
                "vsma20": _opt(row["VolSMA20"]),
                "rs": _opt(rs_val),
            }
        )

    last = d.iloc[-1]
    avwaps = find_anchor_avwaps(d) if len(d) >= 20 else {}
    levels: list[dict[str, Any]] = []
    pos_cfg = load_positions_config()
    held = next((p for p in (pos_cfg.get("positions") or []) if str(p.get("symbol", "")).upper() == sym), None)
    if held:
        ep, sp = float(held["entryPrice"]), float(held["stopPrice"])
        init_sp = float(held.get("initialStop") or (sp if sp < ep else ep * 0.965))
        lock_r = float(pos_cfg.get("lockProfitR", 2.0))
        one_r = max(0.01, abs(ep - init_sp))
        levels.extend([
            {"label": "持仓成本", "price": round(ep, 2), "color": "#e5e7eb"},
            {"label": "当前止损", "price": round(sp, 2), "color": "#ef4444"},
            {"label": f"+{lock_r:.1f}R 锁利", "price": round(ep + lock_r * one_r, 2), "color": "#38bdf8"},
        ])
    else:
        ev_k = "LastEventGap" if "LastEventGap" in avwaps else ("MaxVol90D" if "MaxVol90D" in avwaps else None)
        if ev_k and avwaps[ev_k].get("avwap"):
            levels.append({"label": "事件AVWAP", "price": float(avwaps[ev_k]["avwap"]), "color": "#a78bfa"})

    return {
        "symbol": sym,
        "bars": len(candles),
        "last": {
            "close": round(float(last["Close"]), 2),
            "pct1d": round(float(last["Pct1D"]), 2) if pd.notna(last["Pct1D"]) else 0.0,
            "adr20": round(float(last["ADR20"]), 2) if pd.notna(last["ADR20"]) else None,
            "rvol": round(float(last["RVOL20"]), 2) if pd.notna(last["RVOL20"]) else None,
        },
        "candles": candles,
        "levels": levels,
        "avwaps": avwaps,
    }


def build_universe_enriched() -> dict[str, Any]:
    """Return active Top-100 stocks enriched with cross-sectional RS percentile (1-99) and pinned status."""
    uni = read_json(DATA_DIR / "active_top100.json", default={}) or {}
    raw_stocks = list(uni.get("stocks") or [])
    themes_map = build_stock_themes_map(load_themes_config())
    pinned_syms = {str(x.get("symbol", "")).upper() for x in load_watchlist()}
    rs_vals = [float(s.get("rs_20d") or 0.0) for s in raw_stocks]
    n = len(rs_vals)
    stocks: list[dict[str, Any]] = []
    for s in raw_stocks:
        sym = str(s.get("symbol", "")).upper()
        rs = float(s.get("rs_20d") or 0.0)
        rank_le = sum(1 for v in rs_vals if v <= rs)
        rs_pct = int(round(max(1.0, min(99.0, (rank_le / n) * 99.0)))) if n > 0 else 50
        item = dict(s)
        item["themes"] = themes_map.get(sym, [])
        item["rsRating"] = rs_pct
        item["pinned"] = sym in pinned_syms
        stocks.append(item)
    return {
        "updated_at": uni.get("updated_at", "—"),
        "min_price": uni.get("min_price", 20),
        "min_adr_pct": uni.get("min_adr_pct", 2.2),
        "min_dollar_vol_m": uni.get("min_dollar_vol_m", 80),
        "count": len(stocks),
        "stocks": stocks,
    }


def build_journal_analytics(lots: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Compute equity curve, drawdown curve, R histogram, and win/loss streaks from trades."""
    src_lots = lots if lots is not None else load_journal_lots()
    empty = {"equityCurve": [], "rHistogram": [], "streaks": {"maxWin": 0, "maxLoss": 0, "current": 0}, "bestR": None, "worstR": None}
    if not src_lots:
        return empty
    df = aggregate_lots_by_trade(pd.DataFrame(src_lots))
    if df.empty:
        return empty

    start_eq = float(df["account_equity"].iloc[0] or 100000.0)
    cum_eq = start_eq
    peak_eq = start_eq
    curve: list[dict[str, Any]] = [{"label": "起点", "equity": round(start_eq, 2), "ddPct": 0.0, "tradeId": ""}]
    cur_win = cur_loss = max_win = max_loss = 0
    for _, row in df.iterrows():
        pnl = float(row["pnl"])
        cum_eq += pnl
        peak_eq = max(peak_eq, cum_eq)
        dd_pct = ((cum_eq - peak_eq) / peak_eq * 100.0) if peak_eq > 0 else 0.0
        curve.append({"label": str(row["exit_date"]), "equity": round(cum_eq, 2), "ddPct": round(dd_pct, 2), "tradeId": str(row["trade_id"])})
        if float(row["r_mult"]) > 0:
            cur_win += 1
            cur_loss = 0
            max_win = max(max_win, cur_win)
        else:
            cur_loss += 1
            cur_win = 0
            max_loss = max(max_loss, cur_loss)

    r_series = df["r_mult"].astype(float).tolist()
    bins_spec = [
        ("<-1R", lambda r: r < -1.0),
        ("-1~0R", lambda r: -1.0 <= r <= 0.0),
        ("0~1R", lambda r: 0.0 < r < 1.0),
        ("1~2R", lambda r: 1.0 <= r < 2.0),
        ("2~3R", lambda r: 2.0 <= r < 3.0),
        ("≥3R", lambda r: r >= 3.0),
    ]
    r_hist = [{"label": lbl, "count": sum(1 for r in r_series if pred(r))} for lbl, pred in bins_spec]
    return {
        "equityCurve": curve,
        "rHistogram": r_hist,
        "streaks": {"maxWin": max_win, "maxLoss": max_loss, "current": cur_win if cur_win > 0 else -cur_loss},
        "bestR": round(max(r_series), 2),
        "worstR": round(min(r_series), 2),
    }


def simulate_position_impact(
    symbol: str,
    *,
    entry: float,
    stop: float,
    risk_pct: float | None = None,
) -> dict[str, Any]:
    """Pre-trade risk & Open Heat impact simulator (Account Heat + Theme Heat + ToS OCO preview)."""
    sym = symbol.upper().strip()
    if entry <= 0 or stop <= 0 or stop >= entry:
        raise ValueError("做多模拟需满足：入场价 > 止损价 > 0")
    pos_cfg = load_positions_config()
    equity = float(pos_cfg.get("accountEquity", 100000.0) or 100000.0)
    max_heat = float(pos_cfg.get("maxOpenHeatPct", 3.0) or 3.0)
    max_theme = float(pos_cfg.get("maxThemeHeatPct", 1.5) or 1.5)
    eff_risk = float(risk_pct if (risk_pct is not None and risk_pct > 0) else pos_cfg.get("defaultRiskPct", 0.85))
    themes_map = build_stock_themes_map(load_themes_config())
    sym_themes = themes_map.get(sym, [])[:2]

    cur_heat_dollars = 0.0
    cur_theme_dollars: dict[str, float] = {}
    for p in pos_cfg.get("positions") or []:
        psym = str(p.get("symbol", "")).upper()
        pe, ps, sh = float(p["entryPrice"]), float(p["stopPrice"]), float(p["shares"])
        if ps < pe and sh > 0:
            rd = (pe - ps) * sh
            cur_heat_dollars += rd
            for th in dict.fromkeys(themes_map.get(psym, [])[:2]):
                cur_theme_dollars[th] = cur_theme_dollars.get(th, 0.0) + rd

    cur_heat_pct = cur_heat_dollars / equity * 100.0 if equity > 0 else 0.0
    rem_heat = max(0.0, max_heat - cur_heat_pct)
    plan = build_tos_order_plan(
        symbol=sym,
        close=entry,
        adr20_pct=max(2.2, ((entry - stop) / entry * 100.0)),
        dist_ema20_atr=0.5,
        ema10=entry,
        ema20=entry,
        stop_price=stop,
        equity=equity,
        risk_pct=eff_risk,
        remaining_heat_pct=None,
        max_single_pos_pct=float(pos_cfg.get("maxSinglePosPct", 30.0)),
        lock_profit_r=float(pos_cfg.get("lockProfitR", 2.0)),
        can_open_new=True,
        custom_entry=entry,
    )
    add_risk_pct = float(plan.get("riskPct") or 0.0)
    proj_heat_pct = round(cur_heat_pct + add_risk_pct, 2)
    theme_checks = []
    theme_breached = False
    for th in sym_themes:
        before_pct = round((cur_theme_dollars.get(th, 0.0) / equity * 100.0) if equity > 0 else 0.0, 2)
        after_pct = round(before_pct + add_risk_pct, 2)
        over = after_pct > max_theme + 1e-6
        theme_breached = theme_breached or over
        theme_checks.append({"theme": th, "beforePct": before_pct, "afterPct": after_pct, "limitPct": max_theme, "breached": over})

    return {
        "symbol": sym,
        "shares": plan["shares"],
        "positionPct": plan["positionPct"],
        "addedRiskPct": add_risk_pct,
        "currentHeatPct": round(cur_heat_pct, 2),
        "projectedHeatPct": proj_heat_pct,
        "maxHeatPct": max_heat,
        "remainingHeatPct": round(rem_heat, 2),
        "heatBreached": proj_heat_pct > max_heat + 1e-6,
        "themeChecks": theme_checks,
        "themeBreached": theme_breached,
        "allowed": (proj_heat_pct <= max_heat + 1e-6) and (not theme_breached),
        "tosOrder": plan,
    }
