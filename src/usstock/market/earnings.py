"""Concurrent earnings calendar fetcher with daily disk cache (Finnhub optional + yfinance fallback)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

from usstock.core.io import CACHE_DIR, atomic_write_json, read_json
from usstock.core.secrets_store import get_secret


def _cache_file(ref_date: str, cache_dir: Path | None = None) -> Path:
    return (cache_dir or CACHE_DIR) / f"earnings_{ref_date}.json"


def _fetch_finnhub_earnings_date(symbol: str, ref_date: str, api_key: str) -> str | None:
    """Query Finnhub /calendar/earnings for the next upcoming earnings date within 45 days."""
    end_dt = (pd.Timestamp(ref_date) + timedelta(days=45)).strftime("%Y-%m-%d")
    qs = urllib.parse.urlencode({"from": ref_date, "to": end_dt, "symbol": symbol, "token": api_key})
    url = f"https://finnhub.io/api/v1/calendar/earnings?{qs}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "USStock/1.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        rows = data.get("earningsCalendar") if isinstance(data, dict) else None
        if isinstance(rows, list) and rows:
            dates = sorted(str(r.get("date", ""))[:10] for r in rows if r.get("date"))
            if dates:
                return dates[0]
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError):
        return None
    return None


def _fetch_yfinance_earnings_date(symbol: str) -> str | None:
    try:
        cal = yf.Ticker(symbol).calendar
        if isinstance(cal, dict) and "Earnings Date" in cal:
            dates = cal["Earnings Date"]
            if isinstance(dates, list) and dates:
                d0 = dates[0]
                return d0.strftime("%Y-%m-%d") if hasattr(d0, "strftime") else str(d0)[:10]
    except Exception:
        return None
    return None


def _fetch_single(symbol: str, ref_date: str, finnhub_key: str) -> tuple[str, str | None]:
    if finnhub_key:
        hit = _fetch_finnhub_earnings_date(symbol, ref_date, finnhub_key)
        if hit:
            return symbol, hit
    return symbol, _fetch_yfinance_earnings_date(symbol)


def fetch_earnings_dates_map(
    symbols: list[str],
    as_of: str | None = None,
    *,
    use_cache: bool = True,
    max_workers: int = 6,
    cache_dir: Path | None = None,
) -> dict[str, str | None]:
    """Return {SYMBOL: 'YYYY-MM-DD' | None} with per-day JSON caching and concurrent fetching."""
    unique = list(dict.fromkeys([str(s).upper().strip() for s in symbols if str(s).strip()]))
    if not unique:
        return {}
    ref_date = as_of or datetime.now().strftime("%Y-%m-%d")
    cfile = _cache_file(ref_date, cache_dir)
    cached: dict[str, Any] = read_json(cfile, default={}) if use_cache else {}
    if not isinstance(cached, dict):
        cached = {}

    missing = [s for s in unique if s not in cached]
    if missing:
        finnhub_key = get_secret("USSTOCK_FINNHUB_API_KEY")
        workers = max(1, min(max_workers, len(missing)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_fetch_single, sym, ref_date, finnhub_key) for sym in missing]
            for fut in as_completed(futs):
                try:
                    sym, dt_str = fut.result()
                    cached[sym] = dt_str
                except Exception:
                    continue
        if use_cache:
            try:
                atomic_write_json(cfile, cached)
            except OSError:
                pass

    return {s: (str(cached[s])[:10] if cached.get(s) else None) for s in unique}


def fetch_earnings_days_map(
    symbols: list[str],
    as_of: str | None = None,
    *,
    use_cache: bool = True,
    max_workers: int = 6,
    cache_dir: Path | None = None,
) -> dict[str, int]:
    """Return {SYMBOL: days_until_earnings} for symbols with known earnings dates."""
    ref_date = as_of or datetime.now().strftime("%Y-%m-%d")
    ref_ts = pd.Timestamp(ref_date)
    dates_map = fetch_earnings_dates_map(symbols, as_of=ref_date, use_cache=use_cache, max_workers=max_workers, cache_dir=cache_dir)
    out: dict[str, int] = {}
    for sym, d_str in dates_map.items():
        if not d_str:
            continue
        try:
            out[sym] = int((pd.Timestamp(d_str) - ref_ts).days)
        except Exception:
            continue
    return out
