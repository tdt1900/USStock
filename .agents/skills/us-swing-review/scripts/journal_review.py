"""Trade journal review supporting multi-lot partial scale-outs (Free-Roll), Max Drawdown, and R-multiple attribution."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from tabulate import tabulate

from common import JOURNALS_DIR


def aggregate_lots_by_trade(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate multiple partial-exit rows sharing the same trade_id into weighted swing trade records."""
    df = df.copy()
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    df["exit_date"] = pd.to_datetime(df["exit_date"])
    sign = np.where(df["direction"].astype(str).str.upper() == "SHORT", -1.0, 1.0)
    init_stop = df["initial_stop"] if "initial_stop" in df.columns else df["stop_price"]
    risk_ps = (df["entry_price"] - init_stop).abs().replace(0, np.nan)
    fees = df["fees"] if "fees" in df.columns else 0.0

    df["lot_pnl"] = sign * (df["exit_price"] - df["entry_price"]) * df["shares"] - fees
    df["lot_r"] = sign * (df["exit_price"] - df["entry_price"]) / risk_ps
    df["lot_mfe_r"] = sign * (df["mfe_price"] - df["entry_price"]) / risk_ps
    df["lot_mae_r"] = sign * (df["mae_price"] - df["entry_price"]) / risk_ps

    trades = []
    for tid, grp in df.groupby("trade_id", sort=False):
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
                "trade_id": tid,
                "symbol": first["symbol"],
                "sector": first.get("sector", "未分类"),
                "setup_type": first.get("setup_type", "未分类"),
                "market_regime": first.get("market_regime", "UNKNOWN"),
                "lots": len(grp),
                "shares": int(tot_shares),
                "entry_date": grp["entry_date"].min(),
                "exit_date": grp["exit_date"].max(),
                "hold_days": hold_days,
                "account_equity": float(first.get("account_equity", 100000.0)),
                "pnl": float(grp["lot_pnl"].sum()),
                "r_mult": weighted_r,
                "mfe_r": float(grp["lot_mfe_r"].max()),
                "mae_r": float(grp["lot_mae_r"].min()),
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
    dd = (eq_curve - peaks) / peaks * 100.0
    return float(dd.min())


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze multi-lot trade journal CSV with Free-Roll & R-multiple metrics.")
    parser.add_argument(
        "--file",
        default=str(JOURNALS_DIR / "trade_journal_template.csv"),
        help="Path to trade journal CSV",
    )
    args = parser.parse_args()

    path = Path(args.file)
    if not path.exists():
        raise FileNotFoundError(f"Journal file not found: {path}")

    raw_df = pd.read_csv(path)
    if raw_df.empty:
        print("交易日志为空。")
        return

    df = aggregate_lots_by_trade(raw_df)
    total = len(df)
    wins = df[df["r_mult"] > 0]
    losses = df[df["r_mult"] <= 0]
    win_rate = len(wins) / total * 100.0
    avg_win_r = float(wins["r_mult"].mean()) if not wins.empty else 0.0
    avg_loss_r = float(losses["r_mult"].mean()) if not losses.empty else 0.0
    expectancy_r = float(df["r_mult"].mean())
    gross_win = float(wins["pnl"].sum()) if not wins.empty else 0.0
    gross_loss = abs(float(losses["pnl"].sum())) if not losses.empty else 0.0
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else float("inf")
    free_roll_rate = float(df["free_roll"].mean() * 100.0)
    max_dd_pct = compute_max_drawdown_pct(df)

    print(f"## 实盘交易日志复盘统计 ({path.name} · 支持多批次分批止盈合并)\n")
    summary = [
        ["合并完整交易笔数 / 原始成交流水", f"{total} 笔完整波段 ({len(raw_df)} 条成交批次) | 胜率 {win_rate:.1f}% ({len(wins)}胜/{len(losses)}负)"],
        ["总净盈亏 / 盈亏因子 (PF) / 最大回撤", f"${df['pnl'].sum():,.2f} | PF={profit_factor:.2f} | 账户最大回撤 {max_dd_pct:.2f}%"],
        ["平均盈利 R / 平均亏损 R", f"+{avg_win_r:.2f}R / {avg_loss_r:.2f}R"],
        ["单笔期望值 (Expectancy)", f"{expectancy_r:+.2f}R"],
        ["+2R 减仓推保本转化率 (Free-Roll)", f"{free_roll_rate:.1f}% | 平均持仓 {df['hold_days'].mean():.1f} 天 | 均峰值 MFE +{df['mfe_r'].mean():.2f}R"],
    ]
    print(tabulate(summary, headers=["核心指标", "统计结果"], tablefmt="github"))

    for col, title in [("setup_type", "按交易形态归因"), ("market_regime", "按大盘环境归因")]:
        if col in df.columns:
            print(f"\n### {title}")
            grp = (
                df.groupby(col)
                .agg(
                    trades=("r_mult", "count"),
                    win_rate=("r_mult", lambda s: f"{(s > 0).mean() * 100:.0f}%"),
                    avg_r=("r_mult", lambda s: f"{s.mean():+.2f}R"),
                    sum_r=("r_mult", lambda s: f"{s.sum():+.2f}R"),
                    pnl=("pnl", lambda s: f"${s.sum():,.0f}"),
                )
                .reset_index()
            )
            print(tabulate(grp.values.tolist(), headers=[col, "笔数", "胜率", "均实现R", "总R", "总净盈亏"], tablefmt="github"))


if __name__ == "__main__":
    main()
