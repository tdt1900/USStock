"""Common utilities for US Top-100 Core Moat & High-ADR Swing Trading scripts."""

from __future__ import annotations

import json
import pickle
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

PROJECT_ROOT = Path(__file__).resolve().parents[4]
DATA_DIR = PROJECT_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
REPORTS_DIR = PROJECT_ROOT / "reports"
JOURNALS_DIR = PROJECT_ROOT / "journals"

CACHE_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

NY_TZ = ZoneInfo("America/New_York")


def _is_us_market_holiday(d: date) -> bool:
    """Lightweight check for major NYSE holidays (New Year, July 4, Thanksgiving, Christmas, etc.)."""
    # New Year's Day (observed)
    if (d.month == 1 and d.day == 1) or (d.month == 1 and d.day == 2 and d.weekday() == 0):
        return True
    # Juneteenth (observed)
    if d.month == 6 and d.day == 19:
        return True
    if d.month == 6 and d.day == 18 and d.weekday() == 4:
        return True
    if d.month == 6 and d.day == 20 and d.weekday() == 0:
        return True
    # Independence Day (observed)
    if d.month == 7 and d.day == 4:
        return True
    if d.month == 7 and d.day == 3 and d.weekday() == 4:
        return True
    if d.month == 7 and d.day == 5 and d.weekday() == 0:
        return True
    # Labor Day (1st Monday in Sep)
    if d.month == 9 and d.weekday() == 0 and 1 <= d.day <= 7:
        return True
    # Thanksgiving Day (4th Thursday in Nov)
    if d.month == 11 and d.weekday() == 3 and 22 <= d.day <= 28:
        return True
    # Christmas Day (observed)
    if d.month == 12 and d.day == 25:
        return True
    if d.month == 12 and d.day == 24 and d.weekday() == 4:
        return True
    if d.month == 12 and d.day == 26 and d.weekday() == 0:
        return True
    return False


def _prev_ny_trading_day(d: date) -> date:
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5 or _is_us_market_holiday(cur):
        cur -= timedelta(days=1)
    return cur


def get_us_session_cache_key(now_ny: Optional[datetime] = None) -> Tuple[str, str]:
    """Return (session_date_yyyymmdd, phase) in America/New_York time.

    - During regular US hours (09:30–16:05 ET on trading days): phase='intraday',
      preventing half-finished intraday bars from polluting closing review caches.
    - After 16:05 ET on a trading day: phase='closed' for today's NY date.
    - Before 09:30 ET, weekends, or NYSE holidays: phase='closed' anchored to the
      most recent completed US trading session.
    """
    now_ny = now_ny or datetime.now(NY_TZ)
    d = now_ny.date()
    t = now_ny.time()
    is_trading_day = (d.weekday() < 5) and (not _is_us_market_holiday(d))

    if is_trading_day:
        if time(9, 30) <= t < time(16, 5):
            return d.strftime("%Y%m%d"), "intraday"
        if t >= time(16, 5):
            return d.strftime("%Y%m%d"), "closed"
        prev_d = _prev_ny_trading_day(d)
        return prev_d.strftime("%Y%m%d"), "closed"

    prev_d = _prev_ny_trading_day(d + timedelta(days=1))
    return prev_d.strftime("%Y%m%d"), "closed"


def load_universe_config() -> dict:
    cfg_path = DATA_DIR / "universe_config.json"
    with cfg_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def build_moat_map(cfg: Optional[dict] = None) -> Dict[str, str]:
    """Return mapping from ticker -> moat tier ('CORE_MOAT' | 'EMERGING_MOAT')."""
    cfg = cfg or load_universe_config()
    moat_cfg = cfg.get("moat_tiers", {})
    mapping: Dict[str, str] = {}
    for tier, tickers in moat_cfg.items():
        for t in tickers:
            mapping[t.upper()] = tier
    return mapping


def load_themes_config() -> Dict[str, List[str]]:
    """Load multi-tag theme/mainline mapping from data/themes_config.json."""
    path = DATA_DIR / "themes_config.json"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    raw = data.get("themes", {})
    return {theme: [t.upper() for t in tickers] for theme, tickers in raw.items()}


def build_stock_themes_map(themes_cfg: Optional[Dict[str, List[str]]] = None) -> Dict[str, List[str]]:
    """Return mapping from ticker -> list of themes it belongs to."""
    themes_cfg = themes_cfg if themes_cfg is not None else load_themes_config()
    mapping: Dict[str, List[str]] = {}
    for theme, tickers in themes_cfg.items():
        for t in tickers:
            mapping.setdefault(t.upper(), []).append(theme)
    return mapping


def compute_theme_resonance(
    results_by_sym: Dict[str, dict],
    themes_cfg: Optional[Dict[str, List[str]]] = None,
    min_core_count: int = 4,
) -> List[dict]:
    """Score each theme/mainline by breadth, daily up-ratio, 5D/20D momentum, and leaders.

    Enforces a small-sample guard: themes with < min_core_count active tickers cannot
    be promoted to '🔥强共振主线' (preventing 0/2 or 2/2 statistical noise).
    """
    themes_cfg = themes_cfg if themes_cfg is not None else load_themes_config()
    rows: List[dict] = []
    for theme, tickers in themes_cfg.items():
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

        raw_score = (
            above20_pct * 0.45
            + up_ratio * 100.0 * 0.20
            + avg_5d * 3.0
            + avg_20d * 1.2
        )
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


def build_sector_map(cfg: Optional[dict] = None) -> Dict[str, str]:
    cfg = cfg or load_universe_config()
    mapping: Dict[str, str] = {}
    for sector, tickers in cfg.get("candidate_groups", {}).items():
        for t in tickers:
            mapping[t.upper()] = sector
    return mapping


def load_active_universe() -> Tuple[List[str], Dict[str, str]]:
    """Return (tickers, sector_map). Uses active_top100.json if available, else candidate_groups."""
    cfg = load_universe_config()
    sector_map = build_sector_map(cfg)
    active_path = DATA_DIR / "active_top100.json"
    if active_path.exists():
        with active_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        tickers = [row["symbol"] for row in data.get("stocks", [])]
        if tickers:
            return tickers, sector_map
    tickers = list(dict.fromkeys(sector_map.keys()))
    return tickers, sector_map


def _normalize_single_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in needed):
        return pd.DataFrame()
    df = df[needed].dropna(subset=["Close"])
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    return df


def _resolve_cache_file(cache_tag: str, period: str, interval: str) -> Tuple[Path, Optional[Path]]:
    """Return (primary_session_cache_path, legacy_fallback_path)."""
    ny_session_str, phase = get_us_session_cache_key()
    primary = CACHE_DIR / f"{cache_tag}_{period}_{interval}_{ny_session_str}_{phase}.pkl"
    local_today = datetime.now().strftime("%Y%m%d")
    legacy = CACHE_DIR / f"{cache_tag}_{period}_{interval}_{local_today}.pkl"
    fallback = legacy if (phase == "closed" and legacy.exists()) else None
    return primary, fallback


def fetch_ohlcv_batch(
    tickers: List[str],
    period: str = "1y",
    interval: str = "1d",
    use_cache: bool = True,
    cache_tag: str = "batch",
) -> Dict[str, pd.DataFrame]:
    """Download OHLCV data with US trading-session-aware local caching."""
    unique_tickers = list(dict.fromkeys([t.upper() for t in tickers]))
    cache_file, fallback_file = _resolve_cache_file(cache_tag, period, interval)

    cached: Dict[str, pd.DataFrame] = {}
    if use_cache:
        load_target = cache_file if cache_file.exists() else fallback_file
        if load_target is not None and load_target.exists():
            try:
                with load_target.open("rb") as f:
                    cached = pickle.load(f)
                if load_target != cache_file and cached:
                    with cache_file.open("wb") as wf:
                        pickle.dump(cached, wf)
            except Exception:
                cached = {}

    missing = [t for t in unique_tickers if t not in cached]
    if missing:
        try:
            raw = yf.download(
                tickers=missing,
                period=period,
                interval=interval,
                group_by="ticker",
                auto_adjust=True,
                threads=True,
                progress=False,
            )
        except Exception:
            raw = pd.DataFrame()
        if raw is not None and not raw.empty:
            if len(missing) == 1:
                sym = missing[0]
                df_sym = _normalize_single_df(raw)
                if not df_sym.empty:
                    cached[sym] = df_sym
            else:
                top_levels = set(raw.columns.get_level_values(0))
                for sym in missing:
                    if sym in top_levels:
                        df_sym = _normalize_single_df(raw[sym])
                        if not df_sym.empty:
                            cached[sym] = df_sym
        if use_cache and cached:
            try:
                with cache_file.open("wb") as f:
                    pickle.dump(cached, f)
            except Exception:
                pass

    return {t: cached[t] for t in unique_tickers if t in cached}


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add trend, volatility, and volume indicators to daily OHLCV DataFrame."""
    d = df.copy()
    close = d["Close"]
    high = d["High"]
    low = d["Low"]
    vol = d["Volume"]
    prev_close = close.shift(1)

    d["EMA10"] = close.ewm(span=10, adjust=False).mean()
    d["EMA20"] = close.ewm(span=20, adjust=False).mean()
    d["EMA21"] = close.ewm(span=21, adjust=False).mean()
    d["SMA10"] = close.rolling(10).mean()
    d["SMA20"] = close.rolling(20).mean()
    d["SMA50"] = close.rolling(50).mean()
    d["SMA200"] = close.rolling(200).mean()

    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    d["ATR14"] = tr.rolling(14).mean()
    d["DailyRangePct"] = ((high / low.replace(0, np.nan)) - 1.0) * 100.0
    d["ADR20"] = d["DailyRangePct"].rolling(20).mean()
    d["ADR10"] = d["DailyRangePct"].rolling(10).mean()
    d["ADR5"] = d["DailyRangePct"].rolling(5).mean()

    d["VolSMA20"] = vol.rolling(20).mean()
    d["RVOL20"] = vol / d["VolSMA20"].replace(0, np.nan)
    d["DollarVol"] = close * vol
    d["DollarVol20"] = d["DollarVol"].rolling(20).mean()

    d["Pct1D"] = close.pct_change() * 100.0
    d["Pct5D"] = close.pct_change(5) * 100.0
    d["Pct20D"] = close.pct_change(20) * 100.0
    d["GapPct"] = ((d["Open"] - prev_close) / prev_close.replace(0, np.nan)) * 100.0
    return d


def compute_avwap(df: pd.DataFrame, anchor_pos: int) -> float:
    """Compute Anchored VWAP from integer positional index anchor_pos to end."""
    sub = df.iloc[anchor_pos:]
    if sub.empty:
        return float("nan")
    tp = (sub["High"] + sub["Low"] + sub["Close"]) / 3.0
    vol_sum = sub["Volume"].sum()
    if vol_sum <= 0:
        return float("nan")
    return float((tp * sub["Volume"]).sum() / vol_sum)


def find_anchor_avwaps(df: pd.DataFrame) -> Dict[str, dict]:
    """Compute key Brian Shannon AVWAP levels: YTD, 60d Low, 60d High, Last Event/Gap Day."""
    if len(df) < 20:
        return {}
    res: Dict[str, dict] = {}
    last_close = float(df["Close"].iloc[-1])

    # 1. YTD
    cur_year = df.index[-1].year
    ytd_mask = df.index.year == cur_year
    if ytd_mask.any():
        pos = int(np.argmax(ytd_mask))
        val = compute_avwap(df, pos)
        res["YTD"] = {
            "date": df.index[pos].strftime("%Y-%m-%d"),
            "avwap": round(val, 2),
            "diff_pct": round((last_close / val - 1.0) * 100.0, 2) if val > 0 else None,
        }

    # 2. 60d Swing Low & High
    win = min(60, len(df))
    base_offset = len(df) - win
    sub = df.iloc[base_offset:]
    low_rel = int(np.argmin(sub["Low"].values))
    high_rel = int(np.argmax(sub["High"].values))

    for label, rel_idx in [("SwingLow60D", low_rel), ("SwingHigh60D", high_rel)]:
        pos = base_offset + rel_idx
        val = compute_avwap(df, pos)
        res[label] = {
            "date": df.index[pos].strftime("%Y-%m-%d"),
            "avwap": round(val, 2),
            "diff_pct": round((last_close / val - 1.0) * 100.0, 2) if val > 0 else None,
        }

    # 3. Last Event / High-Volume Gap Day (proxy for last earnings / major catalyst)
    ev_win = min(90, len(df))
    ev_offset = len(df) - ev_win
    ev_sub = df.iloc[ev_offset:]
    gap_cond = (ev_sub["GapPct"].abs() >= 4.0) & (ev_sub["RVOL20"] >= 1.8)
    if gap_cond.any():
        rel_idx = int(np.where(gap_cond.values)[0][-1])
        tag = "LastEventGap"
    else:
        rel_idx = int(np.argmax(ev_sub["Volume"].values))
        tag = "MaxVol90D"
    pos = ev_offset + rel_idx
    val = compute_avwap(df, pos)
    res[tag] = {
        "date": df.index[pos].strftime("%Y-%m-%d"),
        "avwap": round(val, 2),
        "diff_pct": round((last_close / val - 1.0) * 100.0, 2) if val > 0 else None,
    }
    return res


def detect_setups(
    df: pd.DataFrame,
    spy_close: pd.Series,
    moat_tier: Optional[str] = None,
) -> dict:
    """Evaluate swing setups, RS metrics, downside resilience, and composite priority score."""
    if len(df) < 60:
        return {}
    d = add_indicators(df)
    last = d.iloc[-1]
    close = float(last["Close"])
    open_p = float(last["Open"])
    high_p = float(last["High"])
    low_p = float(last["Low"])
    ema10 = float(last["EMA10"])
    ema20 = float(last["EMA20"])
    ema21 = float(last["EMA21"])
    sma50 = float(last["SMA50"])
    sma200 = float(last["SMA200"]) if pd.notna(last["SMA200"]) else float("nan")
    atr14 = float(last["ATR14"]) if pd.notna(last["ATR14"]) else float("nan")
    adr20 = float(last["ADR20"]) if pd.notna(last["ADR20"]) else float("nan")
    adr10 = float(last["ADR10"]) if pd.notna(last["ADR10"]) else float("nan")
    adr5 = float(last["ADR5"]) if pd.notna(last["ADR5"]) else float("nan")
    rvol = float(last["RVOL20"]) if pd.notna(last["RVOL20"]) else 0.0
    gap_pct = float(last["GapPct"]) if pd.notna(last["GapPct"]) else 0.0
    pct1d = float(last["Pct1D"]) if pd.notna(last["Pct1D"]) else 0.0
    pct5d = float(last["Pct5D"]) if pd.notna(last["Pct5D"]) else 0.0
    pct20d = float(last["Pct20D"]) if pd.notna(last["Pct20D"]) else 0.0

    # Relative Strength & Downside Resilience vs SPY
    aligned = pd.concat([d["Close"].rename("stk"), spy_close.rename("spy")], axis=1).dropna()
    rs_new_high_60 = False
    rs_new_high_252 = False
    rs_blue_dot = False
    rs_pct_20d = 0.0
    downside_alpha = 0.0
    if len(aligned) >= 60:
        rs = aligned["stk"] / aligned["spy"]
        rs_now = float(rs.iloc[-1])
        rs_60_max = float(rs.iloc[-60:].max())
        rs_252_max = float(rs.iloc[-min(252, len(rs)):].max())
        rs_new_high_60 = rs_now >= rs_60_max * 0.998
        rs_new_high_252 = rs_now >= rs_252_max * 0.998
        price_60_max = float(d["High"].iloc[-60:].max())
        rs_blue_dot = rs_new_high_60 and (close < price_60_max * 0.99)
        if len(rs) >= 21:
            rs_pct_20d = (rs_now / float(rs.iloc[-21]) - 1.0) * 100.0
        # Measure institutional support on SPY red days over last 25 sessions
        ret_df = aligned.pct_change().tail(25) * 100.0
        spy_red = ret_df[ret_df["spy"] <= -0.4]
        if not spy_red.empty:
            downside_alpha = float((spy_red["stk"] - spy_red["spy"]).mean())

    # Uptrend structure
    uptrend = (close > ema20) and (ema20 > sma50)
    strong_uptrend = uptrend and (close > ema10) and (ema10 > ema20)
    above_200 = pd.notna(sma200) and (close > sma200)

    # Extension from 20EMA in ATR units
    dist_ema20_atr = ((close - ema20) / atr14) if (pd.notna(atr14) and atr14 > 0) else 0.0

    # Progressive VCP / Tight Consolidation (Minervini)
    tightness_ratio = (adr5 / adr20) if (pd.notna(adr20) and adr20 > 0) else 1.0
    box10_hi = float(d["High"].iloc[-10:].max())
    box10_lo = float(d["Low"].iloc[-10:].min())
    box10_pct = ((box10_hi / box10_lo) - 1.0) * 100.0 if box10_lo > 0 else 99.0
    progressive_narrow = pd.notna(adr10) and pd.notna(adr20) and (adr5 <= adr10 * 1.02) and (tightness_ratio <= 0.75)
    box_compressed = pd.notna(adr20) and (box10_pct <= max(adr20 * 2.3, 5.5))
    vol_dry_up = (
        float(d["Volume"].iloc[-5:].mean()) < 0.82 * float(last["VolSMA20"])
        if pd.notna(last["VolSMA20"])
        else False
    )
    vcp_tight = uptrend and progressive_narrow and box_compressed and (abs(close / ema20 - 1.0) <= 0.06)

    # Pocket Pivot (last 10 days max down-day volume)
    last10 = d.iloc[-11:-1]
    down_days = last10[last10["Close"] < last10["Close"].shift(1).fillna(last10["Open"])]
    max_down_vol = float(down_days["Volume"].max()) if not down_days.empty else 0.0
    pocket_pivot = (
        (pct1d > 0.5)
        and (float(last["Volume"]) > max_down_vol)
        and (close >= ema20 * 0.99)
        and (ema20 >= sma50 * 0.98)
        and (dist_ema20_atr <= 2.0)
    )

    # Wedge Pop (Oliver Kell): genuine dip below/into 10&20EMA followed by high-volume reclaim & 5d breakout
    recent5 = d.iloc[-6:-1]
    dipped_below_10 = int((recent5["Close"] < recent5["EMA10"]).sum()) >= 2
    tested_below_20 = bool(((recent5["Close"] <= recent5["EMA20"] * 1.005) | (recent5["Low"] <= recent5["EMA20"] * 0.995)).any())
    wedge_pop = (
        dipped_below_10
        and tested_below_20
        and (close > ema10)
        and (close > ema20)
        and (pct1d >= 1.5)
        and (rvol >= 1.20)
        and (close >= float(recent5["High"].max()) * 0.998)
    )

    # EMA Crossback (Oliver Kell): strictly mutually exclusive from WedgePop!
    # Orderly, low-volume pullback to rising 10/20/21EMA within an established uptrend, not extended.
    ema20_rising = ema20 > float(d["EMA20"].iloc[-6])
    held_trend_prior5 = int((recent5["Close"] >= recent5["EMA20"] * 0.99).sum()) >= 4
    touched_ema = (low_p <= max(ema10, ema20, ema21) * 1.01) and (close >= ema20 * 0.995)
    upper_half_close = ((close - low_p) / max(high_p - low_p, 0.01)) >= 0.50
    ema_crossback = (
        (not wedge_pop)
        and uptrend
        and (ema10 >= ema20 * 0.995)
        and ema20_rising
        and held_trend_prior5
        and touched_ema
        and (close >= open_p or upper_half_close)
        and (rvol <= 1.35)
        and (dist_ema20_atr <= 1.5)
    )

    # Episodic Pivot (Qullamaggie): big catalyst gap + high volume holding open
    ep_gap = (gap_pct >= 5.0) and (rvol >= 1.8) and (close >= open_p * 0.98)

    # Structural pivot & stop reference for ToS order construction
    pivot_high = round(float(d["High"].iloc[-5:].max()), 2)
    recent_low3 = float(d["Low"].tail(3).min())
    base_stop = min(recent_low3, ema20) if close > ema20 else recent_low3
    swing_stop = round(base_stop * 0.995, 2)
    if swing_stop >= close:
        swing_stop = round(close * (1.0 - (adr20 if pd.notna(adr20) else 3.0) / 100.0), 2)

    # AVWAP summary
    avwaps = find_anchor_avwaps(d)
    event_avwap_key = "LastEventGap" if "LastEventGap" in avwaps else ("MaxVol90D" if "MaxVol90D" in avwaps else None)
    event_avwap_diff = avwaps[event_avwap_key]["diff_pct"] if event_avwap_key else None

    tags: List[str] = []
    if ep_gap:
        tags.append("EP跳空")
    if rs_blue_dot:
        tags.append("RS蓝点")
    elif rs_new_high_252:
        tags.append("RS年新高")
    elif rs_new_high_60:
        tags.append("RS60日新高")
    if wedge_pop:
        tags.append("WedgePop")
    elif ema_crossback:
        tags.append("EMACrossback")
    if vcp_tight:
        tags.append("VCP紧缩")
    if pocket_pivot:
        tags.append("口袋支点")
    if vol_dry_up and vcp_tight:
        tags.append("地量")

    # Composite priority score (calibrated for Core Moat + High ADR >= 2.2%)
    score = 0.0
    if strong_uptrend:
        score += 18
    elif uptrend:
        score += 11
    if above_200:
        score += 5
    if moat_tier == "CORE_MOAT":
        score += 8
    elif moat_tier == "EMERGING_MOAT":
        score += 5
    if downside_alpha >= 0.6:
        score += 5
    if rs_blue_dot:
        score += 22
    elif rs_new_high_252:
        score += 18
    elif rs_new_high_60:
        score += 12
    if ep_gap:
        score += 22
    if wedge_pop:
        score += 18
    elif ema_crossback:
        score += 15
    if vcp_tight:
        score += 16
    if pocket_pivot:
        score += 10
    if vol_dry_up and vcp_tight:
        score += 6
    if pd.notna(adr20):
        if 2.2 <= adr20 <= 8.0:
            score += 6
        elif adr20 < 2.2:
            score -= 15
    # Penalize over-extension (> 2.0 ATR above 20EMA) to prevent chasing in extreme markets
    if dist_ema20_atr > 2.5:
        score -= 18
    elif dist_ema20_atr > 2.0:
        score -= 8

    return {
        "close": round(close, 2),
        "pct_1d": round(pct1d, 2),
        "pct_5d": round(pct5d, 2),
        "pct_20d": round(pct20d, 2),
        "gap_pct": round(gap_pct, 2),
        "adr20": round(adr20, 2) if pd.notna(adr20) else None,
        "atr14": round(atr14, 2) if pd.notna(atr14) else None,
        "rvol": round(rvol, 2),
        "dollar_vol20_m": round(float(last["DollarVol20"]) / 1e6, 1) if pd.notna(last["DollarVol20"]) else None,
        "tightness_ratio": round(tightness_ratio, 2),
        "box10_pct": round(box10_pct, 2),
        "dist_ema20_atr": round(dist_ema20_atr, 2),
        "rs_pct_20d": round(rs_pct_20d, 2),
        "downside_alpha": round(downside_alpha, 2),
        "moat_tier": moat_tier,
        "pivot_high": pivot_high,
        "swing_stop": swing_stop,
        "event_avwap_diff": event_avwap_diff,
        "above_20ema": bool(close > ema20),
        "above_50sma": bool(close > sma50),
        "uptrend": bool(uptrend),
        "tags": tags,
        "score": round(score, 1),
        "ema10": round(ema10, 2),
        "ema20": round(ema20, 2),
        "ema21": round(ema21, 2),
        "sma10": round(float(last["SMA10"]), 2) if pd.notna(last["SMA10"]) else None,
        "sma20": round(float(last["SMA20"]), 2) if pd.notna(last["SMA20"]) else None,
        "sma50": round(sma50, 2),
        "sma200": round(sma200, 2) if pd.notna(sma200) else None,
        "avwaps": avwaps,
    }
