"""Multi-lot personal swing trade journal (data/journal/trades.json) with Free-Roll & R attribution."""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from usstock.core.io import JOURNAL_DIR, atomic_write_json, file_lock, read_json
from usstock.market.calendar import ny_now_str, ny_today_str

JOURNAL_PATH = JOURNAL_DIR / "trades.json"


_REQUIRED_CSV_COLS = ("trade_id", "symbol", "entry_date", "exit_date", "shares", "entry_price", "exit_price")


def _fmt_shares(val: float) -> int | float:
    return int(round(val)) if abs(val - round(val)) < 1e-4 else round(val, 4)


def _clean_str(val: Any, default: str) -> str:
    if val is None or pd.isna(val):
        return default
    text = str(val).strip()
    return text or default


def _clean_float(val: Any, default: float) -> float:
    if val is None or pd.isna(val):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if np.isfinite(num) else default


def _lot_dedup_key(lot: dict[str, Any]) -> tuple[Any, ...]:
    return (
        str(lot.get("trade_id", "")).strip(),
        str(lot.get("symbol", "")).strip().upper(),
        str(lot.get("entry_date", "")).strip()[:10],
        str(lot.get("exit_date", "")).strip()[:10],
        round(float(lot.get("shares", 0) or 0), 4),
        round(float(lot.get("entry_price", 0) or 0), 4),
        round(float(lot.get("exit_price", 0) or 0), 4),
    )


def aggregate_lots_by_trade(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate multiple partial-exit rows sharing the same trade_id into weighted swing trade records."""
    if df.empty:
        return pd.DataFrame()
    d = df.copy()
    d["entry_date"] = pd.to_datetime(d["entry_date"], errors="coerce")
    d["exit_date"] = pd.to_datetime(d["exit_date"], errors="coerce")
    for col in ("shares", "entry_price", "exit_price"):
        d[col] = pd.to_numeric(d[col], errors="coerce")
    d = d.dropna(subset=["trade_id", "symbol", "entry_date", "exit_date", "shares", "entry_price", "exit_price"])
    if d.empty:
        return pd.DataFrame()

    direction_ser = d["direction"] if "direction" in d.columns else pd.Series("LONG", index=d.index)
    sign = np.where(direction_ser.fillna("LONG").astype(str).str.upper() == "SHORT", -1.0, 1.0)
    raw_stop = d["initial_stop"] if "initial_stop" in d.columns else (d["stop_price"] if "stop_price" in d.columns else d["entry_price"])
    init_stop = pd.to_numeric(raw_stop, errors="coerce").fillna(d["entry_price"])
    risk_ps = (d["entry_price"] - init_stop).abs().replace(0, np.nan)
    fees = pd.to_numeric(d["fees"], errors="coerce").fillna(0.0) if "fees" in d.columns else 0.0

    d["lot_pnl"] = sign * (d["exit_price"] - d["entry_price"]) * d["shares"] - fees
    d["lot_r"] = (sign * (d["exit_price"] - d["entry_price"]) / risk_ps).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    if "mfe_price" in d.columns:
        mfe_p = pd.to_numeric(d["mfe_price"], errors="coerce")
        d["lot_mfe_r"] = (sign * (mfe_p - d["entry_price"]) / risk_ps).replace([np.inf, -np.inf], np.nan).fillna(d["lot_r"])
    else:
        d["lot_mfe_r"] = d["lot_r"]
    if "mae_price" in d.columns:
        mae_p = pd.to_numeric(d["mae_price"], errors="coerce")
        d["lot_mae_r"] = (sign * (mae_p - d["entry_price"]) / risk_ps).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    else:
        d["lot_mae_r"] = 0.0

    trades: list[dict[str, Any]] = []
    for tid, grp in d.groupby("trade_id", sort=False):
        tot_shares = float(grp["shares"].sum())
        if tot_shares <= 0:
            continue
        w = grp["shares"] / tot_shares
        first = grp.iloc[0]
        hold_days = max(0, int((grp["exit_date"].max() - grp["entry_date"].min()).days))
        weighted_r = float((grp["lot_r"] * w).sum())
        raw_free_roll = first.get("free_roll", False)
        free_roll = bool(len(grp) >= 2 and (grp["lot_r"].max() >= 1.8)) or (not pd.isna(raw_free_roll) and bool(raw_free_roll))
        trades.append(
            {
                "trade_id": str(tid),
                "symbol": str(first["symbol"]).upper(),
                "sector": _clean_str(first.get("sector"), "未分类"),
                "setup_type": _clean_str(first.get("setup_type"), "未分类"),
                "market_regime": _clean_str(first.get("market_regime"), "UNKNOWN"),
                "lots": len(grp),
                "shares": _fmt_shares(tot_shares),
                "entry_date": grp["entry_date"].min().strftime("%Y-%m-%d"),
                "exit_date": grp["exit_date"].max().strftime("%Y-%m-%d"),
                "hold_days": hold_days,
                "account_equity": _clean_float(first.get("account_equity"), 100000.0),
                "pnl": round(float(grp["lot_pnl"].sum()), 2),
                "r_mult": round(weighted_r, 2),
                "mfe_r": round(float(grp["lot_mfe_r"].max()), 2),
                "mae_r": round(float(grp["lot_mae_r"].min()), 2),
                "free_roll": free_roll,
            }
        )
    if not trades:
        return pd.DataFrame()
    return pd.DataFrame(trades).sort_values("exit_date").reset_index(drop=True)


def compute_max_drawdown_pct(trades_df: pd.DataFrame) -> float:
    if trades_df.empty:
        return 0.0
    start_eq = float(trades_df["account_equity"].iloc[0])
    eq_curve = start_eq + trades_df["pnl"].cumsum()
    peaks = np.maximum(start_eq, eq_curve.cummax())
    return round(float(((eq_curve - peaks) / peaks * 100.0).min()), 2)


def load_journal_lots(path: Path | None = None) -> list[dict[str, Any]]:
    doc = read_json(path or JOURNAL_PATH, default={}) or {}
    return list(doc.get("lots") or [])


def save_journal_lots(lots: list[dict[str, Any]], path: Path | None = None) -> Path:
    target = path or JOURNAL_PATH
    payload = {"updatedAt": ny_now_str(), "lots": lots}
    with file_lock(target.with_suffix(".lock")):
        return atomic_write_json(target, payload)


def append_journal_lot(lot: dict[str, Any], *, path: Path | None = None) -> Path:
    target = path or JOURNAL_PATH
    with file_lock(target.with_suffix(".lock")):
        lots = load_journal_lots(target)
        lots.append(lot)
        payload = {"updatedAt": ny_now_str(), "lots": lots}
        return atomic_write_json(target, payload)


def delete_journal_trade(trade_id: str, *, path: Path | None = None) -> int:
    target = path or JOURNAL_PATH
    tid = trade_id.strip()
    with file_lock(target.with_suffix(".lock")):
        lots = load_journal_lots(target)
        kept = [lot for lot in lots if str(lot.get("trade_id", "")).strip() != tid]
        removed = len(lots) - len(kept)
        if removed:
            payload = {"updatedAt": ny_now_str(), "lots": kept}
            atomic_write_json(target, payload)
        return removed


def import_journal_csv_text(raw_text: str, *, path: Path | None = None) -> int:
    df = pd.read_csv(io.StringIO(raw_text))
    if df.empty:
        return 0
    df.columns = [str(c).strip() for c in df.columns]
    missing = [c for c in _REQUIRED_CSV_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"CSV 缺少必需列: {', '.join(missing)}")
    if "initial_stop" not in df.columns and "stop_price" not in df.columns:
        raise ValueError("CSV 缺少必需列: initial_stop（或 stop_price）")
    valid_mask = (
        df["trade_id"].notna()
        & (df["trade_id"].astype(str).str.strip() != "")
        & df["symbol"].notna()
        & (df["symbol"].astype(str).str.strip() != "")
        & pd.to_datetime(df["entry_date"], errors="coerce").notna()
        & pd.to_datetime(df["exit_date"], errors="coerce").notna()
        & (pd.to_datetime(df["exit_date"], errors="coerce") >= pd.to_datetime(df["entry_date"], errors="coerce"))
    )
    for col in ("shares", "entry_price", "exit_price"):
        nums = pd.to_numeric(df[col], errors="coerce")
        valid_mask &= nums.notna() & np.isfinite(nums) & (nums > 0)
    valid_df = df.loc[valid_mask]
    if valid_df.empty or aggregate_lots_by_trade(valid_df).empty:
        raise ValueError("CSV 未包含有效成交记录（请检查日期、股数与价格格式）")

    target = path or JOURNAL_PATH
    with file_lock(target.with_suffix(".lock")):
        lots = load_journal_lots(target)
        seen = {_lot_dedup_key(lot) for lot in lots}
        added = 0
        for row in valid_df.to_dict(orient="records"):
            clean = {k: (None if pd.isna(v) else v) for k, v in row.items()}
            clean.setdefault("direction", "LONG")
            key = _lot_dedup_key(clean)
            if key in seen:
                continue
            seen.add(key)
            lots.append(clean)
            added += 1
        if added:
            payload = {"updatedAt": ny_now_str(), "lots": lots}
            atomic_write_json(target, payload)
        return added


def summarize_journal(lots: list[dict[str, Any]]) -> dict[str, Any]:
    if not lots:
        return {"stats": None, "trades": [], "by_setup": [], "by_regime": []}
    df = aggregate_lots_by_trade(pd.DataFrame(lots))
    if df.empty:
        return {"stats": None, "trades": [], "by_setup": [], "by_regime": []}

    wins = df[df["r_mult"] > 0]
    losses = df[df["r_mult"] <= 0]
    gross_win = float(wins["pnl"].sum()) if not wins.empty else 0.0
    gross_loss = abs(float(losses["pnl"].sum())) if not losses.empty else 0.0
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.9 if gross_win > 0 else 0.0)

    def _group(col: str) -> list[dict[str, Any]]:
        rows = []
        for k, grp in df.groupby(col):
            rows.append(
                {
                    "key": str(k),
                    "count": len(grp),
                    "win_rate": round(float((grp["r_mult"] > 0).mean() * 100.0), 1),
                    "avg_r": round(float(grp["r_mult"].mean()), 2),
                    "pnl": round(float(grp["pnl"].sum()), 2),
                }
            )
        rows.sort(key=lambda r: r["avg_r"], reverse=True)
        return rows

    return {
        "stats": {
            "total_trades": len(df),
            "total_lots": len(lots),
            "win_rate": round(len(wins) / len(df) * 100.0, 1),
            "total_pnl": round(float(df["pnl"].sum()), 2),
            "profit_factor": pf,
            "expectancy_r": round(float(df["r_mult"].mean()), 2),
            "avg_win_r": round(float(wins["r_mult"].mean()), 2) if not wins.empty else 0.0,
            "avg_loss_r": round(float(losses["r_mult"].mean()), 2) if not losses.empty else 0.0,
            "free_roll_rate": round(float(df["free_roll"].mean() * 100.0), 1),
            "max_dd_pct": compute_max_drawdown_pct(df),
            "avg_hold_days": round(float(df["hold_days"].mean()), 1),
        },
        "trades": list(reversed(df.to_dict(orient="records"))),
        "by_setup": _group("setup_type"),
        "by_regime": _group("market_regime"),
    }


def _parse_exec_date(raw: str) -> str:
    txt = str(raw or "").strip()
    for fmt in ("%m/%d/%y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(txt, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return txt[:10] if len(txt) >= 10 else ny_today_str()


def reconcile_tos_fills_to_lots(
    trade_fills: list[dict[str, Any]],
    *,
    market_regime: str = "UNKNOWN",
    default_stop_pct: float = 0.035,
    path: Path | None = None,
) -> int:
    """FIFO-match ToS BUY/SELL fills into closed swing lots and append deduplicated records to trades.json."""
    if not trade_fills:
        return 0
    ordered = sorted(trade_fills, key=lambda r: _parse_exec_date(str(r.get("exec_time", ""))))
    queues: dict[str, list[dict[str, Any]]] = {}
    matched: list[dict[str, Any]] = []

    for fill in ordered:
        sym = str(fill.get("symbol", "")).upper().strip()
        side = str(fill.get("side", "")).upper().strip()
        qty = float(fill.get("qty") or 0)
        price = float(fill.get("price") or 0)
        dt = _parse_exec_date(str(fill.get("exec_time", "")))
        if not sym or qty <= 0 or price <= 0:
            continue
        if side == "BUY":
            queues.setdefault(sym, []).append({"date": dt, "qty": qty, "price": price})
        elif side == "SELL":
            rem = qty
            q = queues.get(sym) or []
            while rem > 1e-6 and q:
                lot_in = q[0]
                take = min(rem, lot_in["qty"])
                entry_p = float(lot_in["price"])
                matched.append(
                    {
                        "trade_id": f"TOS-{sym}-{lot_in['date']}",
                        "symbol": sym,
                        "direction": "LONG",
                        "entry_date": lot_in["date"],
                        "exit_date": dt,
                        "shares": _fmt_shares(take),
                        "entry_price": round(entry_p, 4),
                        "initial_stop": round(entry_p * (1.0 - default_stop_pct), 2),
                        "exit_price": round(price, 4),
                        "setup_type": "ToS自动同步",
                        "market_regime": market_regime,
                        "fees": 0.0,
                    }
                )
                lot_in["qty"] -= take
                rem -= take
                if lot_in["qty"] <= 1e-6:
                    q.pop(0)

    if not matched:
        return 0
    target = path or JOURNAL_PATH
    with file_lock(target.with_suffix(".lock")):
        existing = load_journal_lots(target)
        seen = {_lot_dedup_key(lot) for lot in existing}
        added = 0
        for item in matched:
            key = _lot_dedup_key(item)
            if key in seen:
                continue
            seen.add(key)
            existing.append(item)
            added += 1
        if added:
            atomic_write_json(target, {"updatedAt": ny_now_str(), "lots": existing})
        return added
