"""Batch OHLCV & premarket extended-hours quote fetcher with session cache and retry."""

from __future__ import annotations

import pickle
import time as time_mod
from datetime import time
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

from usstock.core.io import CACHE_DIR
from usstock.market.calendar import NY_TZ, get_us_session_cache_key

INTRADAY_CACHE_TTL_SEC = 300.0


def prune_old_cache(max_age_days: int = 7, *, cache_dir: Path | None = None) -> int:
    """Delete stale .pkl and daily earnings_*.json cache files older than max_age_days."""
    root = cache_dir or CACHE_DIR
    if not root.exists():
        return 0
    cutoff = time_mod.time() - max(1, max_age_days) * 86400.0
    removed = 0
    for pattern in ("*.pkl", "earnings_*.json"):
        for pf in root.glob(pattern):
            try:
                if pf.stat().st_mtime < cutoff:
                    pf.unlink()
                    removed += 1
            except OSError:
                continue
    return removed


def _normalize_single_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [c[0] for c in out.columns]
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in out.columns for c in needed):
        return pd.DataFrame()
    out = out[needed].dropna(subset=["Close"])
    if out.index.tz is not None:
        out.index = out.index.tz_localize(None)
    return out


def _download_with_retry(**kwargs: Any) -> pd.DataFrame:
    last_df = pd.DataFrame()
    for attempt in range(3):
        try:
            raw = yf.download(**kwargs)
            if raw is not None and not raw.empty:
                return raw
            last_df = raw if raw is not None else pd.DataFrame()
        except Exception:
            last_df = pd.DataFrame()
        if attempt < 2:
            time_mod.sleep(0.8 * (attempt + 1))
    return last_df


def _load_cache(cache_file: Path, *, max_age_sec: float | None = None) -> dict[str, pd.DataFrame]:
    if not cache_file.exists():
        return {}
    try:
        if max_age_sec is not None and (time_mod.time() - cache_file.stat().st_mtime) > max_age_sec:
            return {}
        with cache_file.open("rb") as fh:
            data = pickle.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def fetch_ohlcv_batch(
    tickers: list[str],
    period: str = "1y",
    interval: str = "1d",
    use_cache: bool = True,
    cache_tag: str = "batch",
) -> dict[str, pd.DataFrame]:
    """Download daily OHLCV with US session-aware local caching and retry."""
    unique_tickers = list(dict.fromkeys([t.upper() for t in tickers if t]))
    if not unique_tickers:
        return {}

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ny_session_str, phase = get_us_session_cache_key()
    cache_file = CACHE_DIR / f"{cache_tag}_{period}_{interval}_{ny_session_str}_{phase}.pkl"

    ttl = INTRADAY_CACHE_TTL_SEC if phase == "intraday" else None
    cached = _load_cache(cache_file, max_age_sec=ttl) if use_cache else {}
    missing = [t for t in unique_tickers if t not in cached]
    if missing:
        raw = _download_with_retry(
            tickers=missing,
            period=period,
            interval=interval,
            group_by="ticker",
            auto_adjust=True,
            threads=True,
            progress=False,
        )
        if not raw.empty:
            if len(missing) == 1:
                df_sym = _normalize_single_df(raw)
                if not df_sym.empty:
                    cached[missing[0]] = df_sym
            else:
                top_levels = set(raw.columns.get_level_values(0))
                for sym in missing:
                    if sym in top_levels:
                        df_sym = _normalize_single_df(raw[sym])
                        if not df_sym.empty:
                            cached[sym] = df_sym
        if use_cache and cached:
            try:
                with cache_file.open("wb") as fh:
                    pickle.dump(cached, fh)
            except Exception:
                pass
    return {t: cached[t] for t in unique_tickers if t in cached}


def extract_regular_vs_ext_move(df: pd.DataFrame, is_equity: bool = True) -> dict[str, Any] | None:
    """Compute latest extended/intraday price strictly anchored to 16:00 ET regular session close."""
    if df is None or df.empty:
        return None
    d = df.copy()
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = [c[0] for c in d.columns]
    d = d.dropna(subset=["Close"])
    if len(d) < 2:
        return None
    d.index = d.index.tz_convert(NY_TZ) if d.index.tz is not None else d.index.tz_localize(NY_TZ)

    last_price = float(d["Close"].iloc[-1])
    last_ts = d.index[-1]

    if is_equity:
        reg_bars = d[(d.index.time >= time(9, 30)) & (d.index.time <= time(15, 59))]
        prior_reg = reg_bars[reg_bars.index.date < last_ts.date()] if last_ts.time() < time(16, 0) else reg_bars[reg_bars.index.date <= last_ts.date()]
        if not prior_reg.empty:
            ref_ts = prior_reg.index[-1]
            ref_close = float(prior_reg["Close"].iloc[-1])
            ext_bars = d[d.index > ref_ts]
            ext_vol = int(ext_bars["Volume"].fillna(0).sum()) if "Volume" in ext_bars.columns else 0
        else:
            ref_close = float(d["Close"].iloc[0])
            ext_vol = int(d["Volume"].fillna(0).iloc[-1]) if "Volume" in d.columns else 0
    else:
        prev_bars = d[d.index.date < last_ts.date()]
        ref_close = float(prev_bars["Close"].iloc[-1]) if not prev_bars.empty else float(d["Close"].iloc[0])
        ext_vol = 0

    chg_pct = (last_price / ref_close - 1.0) * 100.0 if ref_close > 0 else 0.0
    return {
        "price": round(last_price, 2),
        "ref_close": round(ref_close, 2),
        "chg_pct": round(chg_pct, 2),
        "ext_vol": ext_vol,
        "ts": last_ts.strftime("%Y-%m-%d %H:%M ET"),
    }


def fetch_latest_move(symbols: list[str], is_equity: bool = True) -> dict[str, dict[str, Any]]:
    """Fetch 5d 15m prepost bars to get latest extended-hours price vs true 16:00 ET regular close."""
    out: dict[str, dict[str, Any]] = {}
    if not symbols:
        return out
    raw = _download_with_retry(
        tickers=symbols,
        period="5d",
        interval="15m",
        prepost=True,
        group_by="ticker",
        progress=False,
        threads=True,
    )
    if raw.empty:
        return out
    if len(symbols) == 1:
        mv = extract_regular_vs_ext_move(raw, is_equity=is_equity)
        if mv:
            out[symbols[0]] = mv
        return out
    top_levels = set(raw.columns.get_level_values(0))
    for sym in symbols:
        if sym in top_levels:
            mv = extract_regular_vs_ext_move(raw[sym], is_equity=is_equity)
            if mv:
                out[sym] = mv
    return out
