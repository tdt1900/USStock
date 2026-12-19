"""Path-aware T+3 / T+5 / T+10 swing backtest simulating Stop-Loss & +2.0R Free-Roll unlock."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from usstock.core.io import BACKTEST_DIR, BATTLE_DIR, DAILY_DIR, atomic_write_json, list_json_dates, read_json
from usstock.market.calendar import ny_now_str
from usstock.market.quotes import fetch_ohlcv_batch

HISTORY_PATH = BACKTEST_DIR / "history.json"


def _simulate_path(
    win_df: pd.DataFrame, entry_close: float, stop_price: float, lock_r: float
) -> tuple[bool, bool, float, float]:
    risk_ps = entry_close - stop_price
    max_hi = float(win_df["High"].max())
    mfe_r = round((max_hi - entry_close) / risk_ps, 2)
    lock_target = entry_close + lock_r * risk_ps
    cur_stop = stop_price
    stop_hit = False
    free_roll = False
    realized_r = 0.0
    runner_active = True

    for _, bar in win_df.iterrows():
        b_open, b_hi, b_lo = float(bar["Open"]), float(bar["High"]), float(bar["Low"])
        if b_lo <= cur_stop:
            fill_p = min(b_open, cur_stop)
            if not free_roll:
                stop_hit = True
                realized_r = round((fill_p - entry_close) / risk_ps, 2)
            else:
                realized_r = round(0.5 * lock_r + 0.5 * ((fill_p - entry_close) / risk_ps), 2)
            runner_active = False
            break
        if (not free_roll) and b_hi >= lock_target:
            free_roll = True
            cur_stop = entry_close

    if runner_active:
        end_r = (float(win_df["Close"].iloc[-1]) - entry_close) / risk_ps
        realized_r = round((0.5 * lock_r + 0.5 * end_r) if free_roll else end_r, 2)
    return stop_hit, free_roll, realized_r, mfe_r


def _resolve_order_entry(
    future: pd.DataFrame,
    entry_close: float,
    stop_price: float | None,
    tos_order: dict[str, Any] | None,
    slippage_bps: float,
) -> tuple[bool, float, int, str]:
    """Simulate T+1..T+3 order trigger fill (BREAKOUT_STP_LMT / PULLBACK_LIMIT) with limitCap & slippage."""
    slip = 1.0 + max(0.0, slippage_bps) / 10000.0
    if not isinstance(tos_order, dict):
        return True, round(entry_close * slip, 4), 0, ""
    mode = str(tos_order.get("orderMode") or "")
    trigger = tos_order.get("entryTrigger")
    limit_cap = tos_order.get("limitCap") or trigger
    if mode not in ("BREAKOUT_STP_LMT", "PULLBACK_LIMIT") or not isinstance(trigger, (int, float)) or trigger <= 0:
        return True, round(entry_close * slip, 4), 0, ""

    cap = float(limit_cap)
    trig = float(trigger)
    for idx in range(min(3, len(future))):
        bar = future.iloc[idx]
        b_open, b_hi, b_lo = float(bar["Open"]), float(bar["High"]), float(bar["Low"])
        if mode == "BREAKOUT_STP_LMT":
            if b_open > cap:
                return False, entry_close, idx, "unfilled_gap_chase"
            if b_hi >= trig:
                fill_p = min(cap, max(b_open, trig) * slip)
                return True, round(fill_p, 4), idx, ""
        else:
            if stop_price and b_lo <= stop_price and b_open > trig:
                return False, entry_close, idx, "unfilled_stop_broken"
            if b_lo <= trig:
                fill_p = min(b_open, trig)
                return True, round(fill_p, 4), idx, ""
    return False, entry_close, 0, "unfilled_not_triggered"


def evaluate_ticker_window(
    df: pd.DataFrame,
    spy_df: pd.DataFrame,
    review_date: str,
    entry_close: float,
    stop_price: float | None,
    lock_r: float = 2.0,
    tos_order: dict[str, Any] | None = None,
    slippage_bps: float = 10.0,
) -> dict[str, Any]:
    """Evaluate T+3, T+5, T+10 windows + order-level trigger fill, slippage, Stop & +2.0R Free-Roll."""
    rev_ts = pd.Timestamp(review_date)
    future = df[df.index > rev_ts]
    spy_future = spy_df[spy_df.index > rev_ts]
    spy_base_df = spy_df[spy_df.index <= rev_ts]
    spy_base = float(spy_base_df["Close"].iloc[-1]) if not spy_base_df.empty else None

    elapsed = len(future)
    if elapsed == 0:
        return {
            "elapsed_days": 0, "horizon": "待验证",
            "filled": None, "fill_price": None, "unfilled_reason": "",
            "ret_1d": None, "ret_3d": None, "ret_5d": None, "ret_10d": None,
            "excess_latest": None, "mfe_pct": None, "mae_pct": None, "mfe_r": None,
            "stop_hit": None, "free_roll_unlocked": None, "realized_r": None, "latest_ret": None,
        }

    filled, eff_entry, fill_idx, unfilled_reason = _resolve_order_entry(
        future, entry_close, stop_price, tos_order, slippage_bps
    )

    def _ret_at(n: int) -> float | None:
        if elapsed < n:
            return None
        return round((float(future["Close"].iloc[n - 1]) / eff_entry - 1.0) * 100.0, 2)

    ret_1d, ret_3d, ret_5d, ret_10d = _ret_at(1), _ret_at(3), _ret_at(5), _ret_at(10)
    win_n = min(10, elapsed)
    win_df = future.iloc[fill_idx:win_n] if filled else future.iloc[:win_n]
    mfe_pct = round((float(win_df["High"].max()) / eff_entry - 1.0) * 100.0, 2)
    mae_pct = round((float(win_df["Low"].min()) / eff_entry - 1.0) * 100.0, 2)

    stop_hit: bool | None = None
    free_roll: bool | None = None
    realized_r: float | None = None
    mfe_r: float | None = None
    if filled and stop_price is not None and eff_entry > stop_price:
        stop_hit, free_roll, realized_r, mfe_r = _simulate_path(win_df, eff_entry, stop_price, lock_r)

    raw_latest = ret_10d if ret_10d is not None else (ret_5d if ret_5d is not None else (ret_3d if ret_3d is not None else ret_1d))
    if not filled:
        latest_ret = 0.0
    elif realized_r is not None and stop_price is not None and eff_entry > stop_price and (stop_hit or free_roll):
        latest_ret = round(realized_r * ((eff_entry - stop_price) / eff_entry * 100.0), 2)
    else:
        latest_ret = raw_latest

    horizon = "T+10" if ret_10d is not None else ("T+5" if ret_5d is not None else ("T+3" if ret_3d is not None else f"T+{elapsed}"))
    excess_latest = None
    if spy_base and len(spy_future) >= win_n and latest_ret is not None:
        spy_ret = (float(spy_future["Close"].iloc[win_n - 1]) / spy_base - 1.0) * 100.0
        excess_latest = round(latest_ret - spy_ret, 2)

    return {
        "elapsed_days": elapsed, "horizon": horizon,
        "filled": filled, "fill_price": round(eff_entry, 2) if filled else None, "unfilled_reason": unfilled_reason,
        "ret_1d": ret_1d, "ret_3d": ret_3d, "ret_5d": ret_5d, "ret_10d": ret_10d,
        "excess_latest": excess_latest, "mfe_pct": mfe_pct, "mae_pct": mae_pct, "mfe_r": mfe_r,
        "stop_hit": stop_hit, "free_roll_unlocked": free_roll, "realized_r": realized_r, "latest_ret": latest_ret,
    }


def classify_verdict(participation: str, metrics: dict[str, Any]) -> str:
    if metrics["elapsed_days"] == 0 or metrics["latest_ret"] is None:
        return "待验证"
    if metrics.get("filled") is False:
        reason = str(metrics.get("unfilled_reason") or "")
        if reason == "unfilled_gap_chase":
            return "未成交·高开禁追"
        if reason == "unfilled_stop_broken":
            return "未成交·破位作废"
        return "未成交·未触发"
    ret = metrics["latest_ret"]
    exc = metrics["excess_latest"] if metrics["excess_latest"] is not None else 0.0
    stop_hit = bool(metrics.get("stop_hit"))
    free_roll = bool(metrics.get("free_roll_unlocked"))

    if participation == "跟踪":
        if free_roll or (ret > 0 and not stop_hit):
            return "对了"
        return "错了" if (stop_hit or ret <= -2.0) else "中性观察"
    if participation == "观察":
        if free_roll or ret >= 2.0:
            return "观察·走强"
        return "观察·走弱" if (stop_hit or ret <= -2.0) else "观察·震荡"
    if ret <= 0 or exc <= -1.0:
        return "对了·避坑"
    return "偏严踏空" if (ret >= 4.0 and exc >= 2.0) else "中性观察"


def run_backtest_eval(*, use_cache: bool = True) -> dict[str, Any]:
    """Evaluate all archived daily JSONs and persist structured backtest ledger to data/backtest/history.json."""
    daily_files = sorted(DAILY_DIR.glob("*.json")) if DAILY_DIR.exists() else []
    docs = [d for d in (read_json(p) for p in daily_files) if isinstance(d, dict) and d.get("mode") == "closing"]
    if not docs:
        payload = {"updated_at": ny_now_str("%Y-%m-%d %H:%M:%S"), "dates": [], "records": []}
        atomic_write_json(HISTORY_PATH, payload)
        return payload

    syms = {"SPY"}
    for doc in docs:
        for item in doc.get("focusList", []):
            syms.add(str(item["symbol"]).upper())

    ohlcv = fetch_ohlcv_batch(sorted(syms), period="1y", interval="1d", use_cache=use_cache, cache_tag="daily1y")
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY data unavailable for backtest evaluation.")

    records: list[dict[str, Any]] = []
    dates: list[str] = []
    for doc in docs:
        rev_date = str(doc["date"])
        dates.append(rev_date)
        regime = str((doc.get("regime") or {}).get("status", "UNKNOWN"))
        for item in doc.get("focusList", []):
            sym = str(item["symbol"]).upper()
            df = ohlcv.get(sym)
            if df is None or df.empty:
                continue
            metrics = evaluate_ticker_window(
                df, spy_df, rev_date, float(item["close"]), item.get("stopPrice"), tos_order=item.get("tosOrder")
            )
            rec = {
                "review_date": rev_date,
                "regime": regime,
                "kind": "focus",
                "symbol": sym,
                "moat_tier": item.get("moatTier", ""),
                "participation": item.get("participation", "观察"),
                "theme_resonance": item.get("themeResonance", ""),
                "setups": item.get("setups", []),
                "entry_close": float(item["close"]),
                "stop_price": item.get("stopPrice"),
                "verdict": classify_verdict(str(item.get("participation", "观察")), metrics),
            }
            rec.update(metrics)
            records.append(rec)

    payload = {"updated_at": ny_now_str("%Y-%m-%d %H:%M:%S"), "dates": dates, "records": records}
    atomic_write_json(HISTORY_PATH, payload)
    return payload


def summarize_backtest(records: list[dict[str, Any]], updated_at: str = "—") -> dict[str, Any]:
    """Compute honest fill-aware backtest KPIs and attribution tables by regime, moat tier, and setup."""
    settled = [r for r in records if r.get("verdict") not in (None, "", "待验证")]
    unfilled = [r for r in settled if r.get("filled") is False]
    filled = [r for r in settled if r.get("filled") is not False]
    wins = [r for r in filled if r.get("verdict") in ("对了", "对了·避坑", "观察·走强")]
    free_rolls = [r for r in filled if r.get("free_roll_unlocked") is True]
    rs = [float(r["realized_r"]) for r in filled if r.get("realized_r") is not None]
    pos_r = sum(x for x in rs if x > 0)
    neg_r = abs(sum(x for x in rs if x < 0))
    pf = round(pos_r / neg_r, 2) if neg_r > 0 else (99.9 if pos_r > 0 else 0.0)

    def _group(key_fn: Any) -> list[dict[str, Any]]:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for r in filled:
            k = str(key_fn(r) or "未分类")
            buckets.setdefault(k, []).append(r)
        out: list[dict[str, Any]] = []
        for k, items in buckets.items():
            grp_r = [float(x["realized_r"]) for x in items if x.get("realized_r") is not None]
            grp_w = sum(1 for x in items if x.get("verdict") in ("对了", "对了·避坑", "观察·走强"))
            grp_fr = sum(1 for x in items if x.get("free_roll_unlocked") is True)
            out.append(
                {
                    "key": k,
                    "count": len(items),
                    "win_rate": round(grp_w / len(items) * 100.0, 1),
                    "free_roll_rate": round(grp_fr / len(items) * 100.0, 1),
                    "avg_r": round(sum(grp_r) / len(grp_r), 2) if grp_r else None,
                }
            )
        out.sort(key=lambda row: (row["avg_r"] is None, -(row["avg_r"] or 0.0)))
        return out

    return {
        "total": len(records),
        "settled": len(settled),
        "filled_count": len(filled),
        "unfilled_count": len(unfilled),
        "fill_rate": round(len(filled) / len(settled) * 100.0, 1) if settled else None,
        "win_rate": round(len(wins) / len(filled) * 100.0, 1) if filled else None,
        "free_roll_rate": round(len(free_rolls) / len(filled) * 100.0, 1) if filled else None,
        "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
        "profit_factor": pf if rs else None,
        "updated_at": updated_at,
        "by_regime": _group(lambda r: r.get("regime") or "UNKNOWN"),
        "by_moat": _group(lambda r: r.get("moat_tier") or "UNCLASSIFIED"),
        "by_setup": _group(lambda r: (r.get("setups") or ["无形态"])[0]),
    }


def battle_execution_summary(base_dir: Path | None = None) -> dict[str, Any]:
    """Summarize execution discipline across archived daily battle plans."""
    root = base_dir or BATTLE_DIR
    dates = list_json_dates(root)
    counts: dict[str, int] = {"FILLED": 0, "SKIPPED": 0, "CHASING_VOID": 0, "INVALIDATED": 0, "TRIGGERED": 0, "OTHER": 0}
    total_picks = 0
    for d in dates:
        doc = read_json(root / f"{d}.json", default={}) or {}
        for p in doc.get("picks") or []:
            total_picks += 1
            st = str(p.get("state") or "OTHER").upper()
            if st in counts:
                counts[st] += 1
            else:
                counts["OTHER"] += 1
    decided = counts["FILLED"] + counts["SKIPPED"]
    return {
        "days": len(dates),
        "total_picks": total_picks,
        "counts": counts,
        "fill_rate": round(counts["FILLED"] / total_picks * 100.0, 1) if total_picks else None,
        "action_rate": round(decided / total_picks * 100.0, 1) if total_picks else None,
    }
