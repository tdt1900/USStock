"""Multi-lot personal swing trade journal (data/journal/trades.json) with Free-Roll & R attribution."""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from usstock.core.io import JOURNAL_DIR, atomic_write_json, file_lock, read_json

JOURNAL_PATH = JOURNAL_DIR / "trades.json"


def aggregate_lots_by_trade(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate multiple partial-exit rows sharing the same trade_id into weighted swing trade records."""
    if df.empty:
        return pd.DataFrame()
    d = df.copy()
    d["entry_date"] = pd.to_datetime(d["entry_date"])
    d["exit_date"] = pd.to_datetime(d["exit_date"])
    sign = np.where(d["direction"].astype(str).str.upper() == "SHORT", -1.0, 1.0)
    init_stop = d["initial_stop"] if "initial_stop" in d.columns else d["stop_price"]
    risk_ps = (d["entry_price"] - init_stop).abs().replace(0, np.nan)
    fees = d["fees"] if "fees" in d.columns else 0.0

    d["lot_pnl"] = sign * (d["exit_price"] - d["entry_price"]) * d["shares"] - fees
    d["lot_r"] = sign * (d["exit_price"] - d["entry_price"]) / risk_ps
    d["lot_mfe_r"] = (sign * (d["mfe_price"] - d["entry_price"]) / risk_ps) if "mfe_price" in d.columns else d["lot_r"]
    d["lot_mae_r"] = (sign * (d["mae_price"] - d["entry_price"]) / risk_ps) if "mae_price" in d.columns else 0.0

    trades: list[dict[str, Any]] = []
    for tid, grp in d.groupby("trade_id", sort=False):
        tot_shares = float(grp["shares"].sum())
        if tot_shares <= 0:
            continue
        w = grp["shares"] / tot_shares
        first = grp.iloc[0]
        hold_days = max(0, int((grp["exit_date"].max() - grp["entry_date"].min()).days))
        weighted_r = float((grp["lot_r"] * w).sum())
        free_roll = bool(len(grp) >= 2 and (grp["lot_r"].max() >= 1.8)) or bool(first.get("free_roll", False))
        trades.append(
            {
                "trade_id": str(tid),
                "symbol": str(first["symbol"]).upper(),
                "sector": str(first.get("sector", "未分类")),
                "setup_type": str(first.get("setup_type", "未分类")),
                "market_regime": str(first.get("market_regime", "UNKNOWN")),
                "lots": len(grp),
                "shares": int(round(tot_shares)),
                "entry_date": grp["entry_date"].min().strftime("%Y-%m-%d"),
                "exit_date": grp["exit_date"].max().strftime("%Y-%m-%d"),
                "hold_days": hold_days,
                "account_equity": float(first.get("account_equity", 100000.0)),
                "pnl": round(float(grp["lot_pnl"].sum()), 2),
                "r_mult": round(weighted_r, 2),
                "mfe_r": round(float(grp["lot_mfe_r"].max()), 2),
                "mae_r": round(float(grp["lot_mae_r"].min()), 2),
                "free_roll": free_roll,
            }
        )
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
    payload = {"updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"), "lots": lots}
    with file_lock(target.with_suffix(".lock")):
        return atomic_write_json(target, payload)


def import_journal_csv_text(raw_text: str, *, path: Path | None = None) -> int:
    df = pd.read_csv(io.StringIO(raw_text))
    if df.empty:
        return 0
    lots = load_journal_lots(path)
    for row in df.to_dict(orient="records"):
        lots.append({k: (None if pd.isna(v) else v) for k, v in row.items()})
    save_journal_lots(lots, path)
    return len(df)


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
