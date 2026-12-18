"""Core/Emerging Moat universe config, theme resonance scoring, and Top-100 builder."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from usstock.core.io import DATA_DIR, atomic_write_json, read_json
from usstock.market.indicators import add_indicators
from usstock.market.quotes import fetch_ohlcv_batch


def load_universe_config() -> dict[str, Any]:
    return read_json(DATA_DIR / "universe_config.json", default={}) or {}


def build_moat_map(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    src = cfg or load_universe_config()
    mapping: dict[str, str] = {}
    for tier, tickers in (src.get("moat_tiers") or {}).items():
        for t in tickers:
            mapping[str(t).upper()] = tier
    return mapping


def build_sector_map(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    src = cfg or load_universe_config()
    mapping: dict[str, str] = {}
    for sector, tickers in (src.get("candidate_groups") or {}).items():
        for t in tickers:
            mapping[str(t).upper()] = sector
    return mapping


def load_themes_config() -> dict[str, list[str]]:
    data = read_json(DATA_DIR / "themes_config.json", default={}) or {}
    raw = data.get("themes") or {}
    out: dict[str, list[str]] = {}
    for theme, val in raw.items():
        tickers = val if isinstance(val, list) else (val.get("tickers", []) if isinstance(val, dict) else [])
        out[theme] = [str(t).upper() for t in tickers]
    return out


def build_stock_themes_map(themes_cfg: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    cfg = themes_cfg if themes_cfg is not None else load_themes_config()
    mapping: dict[str, list[str]] = {}
    for theme, tickers in cfg.items():
        for t in tickers:
            mapping.setdefault(t.upper(), []).append(theme)
    return mapping


def load_active_universe() -> tuple[list[str], dict[str, str]]:
    cfg = load_universe_config()
    sector_map = build_sector_map(cfg)
    active = read_json(DATA_DIR / "active_top100.json", default={}) or {}
    tickers = [str(row["symbol"]).upper() for row in active.get("stocks", []) if row.get("symbol")]
    if tickers:
        return tickers, sector_map
    return list(dict.fromkeys(sector_map.keys())), sector_map


def compute_theme_resonance(
    results_by_sym: dict[str, dict[str, Any]],
    themes_cfg: dict[str, list[str]] | None = None,
    min_core_count: int = 4,
) -> list[dict[str, Any]]:
    """Score each theme by breadth, daily up-ratio, 5D/20D momentum, and leaders with small-sample guard."""
    cfg = themes_cfg if themes_cfg is not None else load_themes_config()
    rows: list[dict[str, Any]] = []
    for theme, tickers in cfg.items():
        items = [results_by_sym[t] for t in tickers if t in results_by_sym]
        if len(items) < 2:
            continue
        n = len(items)
        small_sample = n < min_core_count
        up_today = sum(1 for x in items if x["pct_1d"] > 0)
        up_ratio = up_today / n
        above20 = sum(1 for x in items if x["above_20ema"])
        above20_pct = above20 / n * 100.0
        avg_1d = sum(x["pct_1d"] for x in items) / n
        avg_5d = sum(x["pct_5d"] for x in items) / n
        avg_20d = sum(x["pct_20d"] for x in items) / n
        avg_rvol = sum(x["rvol"] for x in items) / n

        if not small_sample and above20_pct >= 60.0 and (avg_5d > 0.5 or up_ratio >= 0.6) and up_today >= 2:
            status = "🔥强共振主线"
        elif small_sample and above20_pct >= 60.0 and avg_5d > 0.5:
            status = "⚡局部活跃(小样本)"
        elif up_ratio >= 0.7 and avg_1d >= 1.0 and up_today >= 2:
            status = "⚡资金启动"
        elif above20_pct <= 25.0 and avg_5d < -1.0:
            status = "🧊弱势退潮"
        else:
            status = "〰️分化震荡"

        raw_score = above20_pct * 0.45 + up_ratio * 100.0 * 0.20 + avg_5d * 3.0 + avg_20d * 1.2
        res_score = raw_score * (0.78 if small_sample else 1.0)
        leaders = sorted(items, key=lambda x: (x["rs_pct_20d"], x["pct_5d"]), reverse=True)[:3]
        rows.append(
            {
                "theme": theme,
                "count": n,
                "small_sample": small_sample,
                "up_today": up_today,
                "up_ratio_pct": round(up_ratio * 100.0, 0),
                "above20_cnt": above20,
                "above20_pct": round(above20_pct, 0),
                "avg_1d": round(avg_1d, 2),
                "avg_5d": round(avg_5d, 2),
                "avg_20d": round(avg_20d, 2),
                "avg_rvol": round(avg_rvol, 2),
                "status": status,
                "resonance_score": round(res_score, 1),
                "leaders": [f"{x['symbol']}({x['pct_5d']:+.1f}%)" for x in leaders],
            }
        )
    rows.sort(key=lambda r: r["resonance_score"], reverse=True)
    return rows


def build_active_universe(*, use_cache: bool = True, top_n: int = 100) -> dict[str, Any]:
    """Screen CORE_MOAT + EMERGING_MOAT candidates by Price, DollarVol, and ADR>=2.2%, saving active_top100.json."""
    cfg = load_universe_config()
    rules = cfg.get("screening_rules") or {}
    min_price = float(rules.get("min_price", 20.0))
    min_adr = max(2.2, float(rules.get("min_adr_pct", 2.2)))
    min_dvol_m = float(rules.get("min_dollar_vol_m", 80.0))

    sector_map = build_sector_map(cfg)
    moat_map = build_moat_map(cfg)
    candidates = list(dict.fromkeys(list(sector_map.keys()) + list(moat_map.keys())))

    ohlcv = fetch_ohlcv_batch(["SPY"] + candidates, period="3mo", interval="1d", use_cache=use_cache, cache_tag="universe")
    spy_df = ohlcv.get("SPY")
    spy_ret20 = float(spy_df["Close"].pct_change(20).iloc[-1] * 100.0) if (spy_df is not None and len(spy_df) > 21) else 0.0

    rows: list[dict[str, Any]] = []
    for sym in candidates:
        df = ohlcv.get(sym)
        if df is None or len(df) < 25:
            continue
        d = add_indicators(df)
        last = d.iloc[-1]
        close = float(last["Close"])
        adr20 = float(last["ADR20"]) if pd.notna(last["ADR20"]) else 0.0
        dvol_m = float(last["DollarVol20"]) / 1e6 if pd.notna(last["DollarVol20"]) else 0.0
        vol20_m = float(last["VolSMA20"]) / 1e6 if pd.notna(last["VolSMA20"]) else 0.0
        pct20 = float(last["Pct20D"]) if pd.notna(last["Pct20D"]) else 0.0
        if close < min_price or adr20 < min_adr or dvol_m < min_dvol_m:
            continue
        rs20 = pct20 - spy_ret20
        tier = moat_map.get(sym, "EMERGING_MOAT")
        rank_score = min(dvol_m, 2000.0) / 100.0 * 1.5 + adr20 * 3.0 + rs20 * 0.8 + (6.0 if tier == "CORE_MOAT" else 2.0)
        rows.append(
            {
                "symbol": sym,
                "sector": sector_map.get(sym, "其他"),
                "moat_tier": tier,
                "close": round(close, 2),
                "dollar_vol20_m": round(dvol_m, 1),
                "vol20_m": round(vol20_m, 2),
                "adr20_pct": round(adr20, 2),
                "pct_20d": round(pct20, 2),
                "rs_20d": round(rs20, 2),
                "rank_score": round(rank_score, 1),
            }
        )

    rows.sort(key=lambda r: r["rank_score"], reverse=True)
    selected = rows[:top_n]
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(selected),
        "min_price": min_price,
        "min_adr_pct": min_adr,
        "min_dollar_vol_m": min_dvol_m,
        "stocks": selected,
    }
    atomic_write_json(DATA_DIR / "active_top100.json", payload)
    return payload
