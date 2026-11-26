"""Path-aware T+3 / T+5 / T+10 swing backtest simulating Stop-Loss & +2.0R Free-Roll Breakeven unlock."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from tabulate import tabulate

from common import DATA_DIR, PROJECT_ROOT, fetch_ohlcv_batch

DAILY_DIR = DATA_DIR / "daily"
BACKTEST_DIR = DATA_DIR / "backtest"
DOCS_DIR = PROJECT_ROOT / "docs"
HISTORY_PATH = BACKTEST_DIR / "history.json"
LEDGER_PATH = DOCS_DIR / "回测优化台账.md"

BACKTEST_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR.mkdir(parents=True, exist_ok=True)


def evaluate_ticker_window(
    df: pd.DataFrame,
    spy_df: pd.DataFrame,
    review_date: str,
    entry_close: float,
    stop_price: Optional[float],
    lock_r: float = 2.0,
) -> dict:
    """Evaluate T+3, T+5, T+10 windows + bar-by-bar Stop & +2.0R Free-Roll simulation."""
    rev_ts = pd.Timestamp(review_date)
    future = df[df.index > rev_ts]
    spy_future = spy_df[spy_df.index > rev_ts]
    spy_base_df = spy_df[spy_df.index <= rev_ts]
    spy_base = float(spy_base_df["Close"].iloc[-1]) if not spy_base_df.empty else None

    elapsed = len(future)
    if elapsed == 0:
        return {
            "elapsed_days": 0,
            "horizon": "待验证",
            "ret_1d": None,
            "ret_3d": None,
            "ret_5d": None,
            "ret_10d": None,
            "excess_latest": None,
            "mfe_pct": None,
            "mae_pct": None,
            "mfe_r": None,
            "stop_hit": None,
            "free_roll_unlocked": None,
            "realized_r": None,
            "latest_ret": None,
        }

    def _ret_at(n: int) -> Optional[float]:
        if elapsed < n:
            return None
        return round((float(future["Close"].iloc[n - 1]) / entry_close - 1.0) * 100.0, 2)

    ret_1d = _ret_at(1)
    ret_3d = _ret_at(3)
    ret_5d = _ret_at(5)
    ret_10d = _ret_at(10)

    win_n = min(10, elapsed)
    win_df = future.iloc[:win_n]
    max_hi = float(win_df["High"].max())
    min_lo = float(win_df["Low"].min())
    mfe_pct = round((max_hi / entry_close - 1.0) * 100.0, 2)
    mae_pct = round((min_lo / entry_close - 1.0) * 100.0, 2)

    # Path-dependent simulation: Stop-loss vs +2.0R Free-Roll (50% locked @ +2R, 50% moved to Breakeven)
    stop_hit = False
    free_roll_unlocked = False
    realized_r: Optional[float] = None
    mfe_r: Optional[float] = None

    if stop_price is not None and entry_close > stop_price:
        risk_ps = entry_close - stop_price
        mfe_r = round((max_hi - entry_close) / risk_ps, 2)
        lock_target = entry_close + lock_r * risk_ps
        cur_stop = stop_price
        runner_active = True

        for _, bar in win_df.iterrows():
            b_open = float(bar["Open"])
            b_hi = float(bar["High"])
            b_lo = float(bar["Low"])

            # Check stop first (conservative: gap-down below stop fills at Open!)
            if b_lo <= cur_stop:
                fill_p = min(b_open, cur_stop)
                if not free_roll_unlocked:
                    stop_hit = True
                    realized_r = round((fill_p - entry_close) / risk_ps, 2)
                else:
                    # Half was already locked at +lock_r, remaining half stopped at breakeven (or gap)
                    rem_r = (fill_p - entry_close) / risk_ps
                    realized_r = round(0.5 * lock_r + 0.5 * rem_r, 2)
                runner_active = False
                break

            if (not free_roll_unlocked) and b_hi >= lock_target:
                free_roll_unlocked = True
                cur_stop = entry_close

        if runner_active:
            end_close = float(win_df["Close"].iloc[-1])
            end_r = (end_close - entry_close) / risk_ps
            if free_roll_unlocked:
                realized_r = round(0.5 * lock_r + 0.5 * end_r, 2)
            else:
                realized_r = round(end_r, 2)

    # Effective return respects stop-out instead of pretending stopped trades recovered!
    raw_latest = ret_10d if ret_10d is not None else (ret_5d if ret_5d is not None else (ret_3d if ret_3d is not None else ret_1d))
    if stop_hit and stop_price is not None and realized_r is not None:
        risk_pct = (entry_close - stop_price) / entry_close * 100.0
        latest_ret = round(realized_r * risk_pct, 2)
    else:
        latest_ret = raw_latest

    horizon = (
        "T+10"
        if ret_10d is not None
        else ("T+5" if ret_5d is not None else ("T+3" if ret_3d is not None else f"T+{elapsed}"))
    )

    excess_latest = None
    if spy_base and len(spy_future) >= win_n and latest_ret is not None:
        spy_ret = (float(spy_future["Close"].iloc[win_n - 1]) / spy_base - 1.0) * 100.0
        excess_latest = round(latest_ret - spy_ret, 2)

    return {
        "elapsed_days": elapsed,
        "horizon": horizon,
        "ret_1d": ret_1d,
        "ret_3d": ret_3d,
        "ret_5d": ret_5d,
        "ret_10d": ret_10d,
        "excess_latest": excess_latest,
        "mfe_pct": mfe_pct,
        "mae_pct": mae_pct,
        "mfe_r": mfe_r,
        "stop_hit": stop_hit if stop_price is not None else None,
        "free_roll_unlocked": free_roll_unlocked if stop_price is not None else None,
        "realized_r": realized_r,
        "latest_ret": latest_ret,
    }


def classify_verdict(participation: str, metrics: dict) -> str:
    """Attribution verdict incorporating Free-Roll unlock & true path stop-out."""
    if metrics["elapsed_days"] == 0 or metrics["latest_ret"] is None:
        return "待验证"
    ret = metrics["latest_ret"]
    exc = metrics["excess_latest"] if metrics["excess_latest"] is not None else 0.0
    stop_hit = bool(metrics.get("stop_hit"))
    free_roll = bool(metrics.get("free_roll_unlocked"))

    if participation == "跟踪":
        if free_roll or (ret > 0 and not stop_hit):
            return "对了"
        if stop_hit or ret <= -2.0:
            return "错了"
        return "中性观察"

    if participation == "观察":
        if free_roll or ret >= 2.0:
            return "观察·走强"
        if stop_hit or ret <= -2.0:
            return "观察·走弱"
        return "观察·震荡"

    if ret <= 0 or exc <= -1.0:
        return "对了·避坑"
    if ret >= 4.0 and exc >= 2.0:
        return "偏严踏空"
    return "中性观察"


def _agg_stats(records: List[dict]) -> dict:
    evaled = [r for r in records if r["elapsed_days"] > 0 and r["latest_ret"] is not None]
    if not evaled:
        return {
            "n": 0,
            "pending": len(records),
            "avg_3d": "—",
            "avg_5d": "—",
            "avg_10d": "—",
            "avg_r": "—",
            "free_rate": "—",
            "win_rate": "—",
            "stop_rate": "—",
        }

    def _mean_pct(key: str) -> str:
        vals = [r[key] for r in evaled if r.get(key) is not None]
        return f"{np.mean(vals):+.2f}%" if vals else "—"

    r_vals = [r["realized_r"] for r in evaled if r.get("realized_r") is not None]
    avg_r = f"{np.mean(r_vals):+.2f}R" if r_vals else "—"

    free_vals = [r["free_roll_unlocked"] for r in evaled if r.get("free_roll_unlocked") is not None]
    free_rate = f"{sum(free_vals) / len(free_vals) * 100:.1f}%" if free_vals else "—"

    wins = sum(1 for r in evaled if (r.get("realized_r") or r["latest_ret"]) > 0)
    stops = [r["stop_hit"] for r in evaled if r.get("stop_hit") is not None]
    stop_rate = f"{sum(stops) / len(stops) * 100:.1f}%" if stops else "—"

    return {
        "n": len(evaled),
        "pending": len(records) - len(evaled),
        "avg_3d": _mean_pct("ret_3d"),
        "avg_5d": _mean_pct("ret_5d"),
        "avg_10d": _mean_pct("ret_10d"),
        "avg_r": avg_r,
        "free_rate": free_rate,
        "win_rate": f"{wins / len(evaled) * 100:.1f}%",
        "stop_rate": stop_rate,
    }


def render_ledger_markdown(history: dict) -> str:
    records = history.get("records", [])
    days_cnt = len(history.get("dates", []))
    evaled_cnt = sum(1 for r in records if r["elapsed_days"] > 0)
    pending_cnt = len(records) - evaled_cnt

    lines = [
        "# 美股护城河波段路径感知回测与无风险转化台账",
        "",
        f"> 自动维护文件（由 `scripts/eval_swing.py` 生成，模拟真实盘中止损与 `+2.0R` 减半推保本路径）。"
        f"最新更新：`{history['updated_at']}` · 累计复盘天数：`{days_cnt}` 天 · 已验证：`{evaled_cnt}` · 待验证：`{pending_cnt}`。",
        "",
    ]

    def _append_group_table(title: str, key_fn, order: Optional[List[str]] = None) -> None:
        lines.append(f"## {title}\n")
        buckets: Dict[str, List[dict]] = defaultdict(list)
        for rec in records:
            keys = key_fn(rec)
            if isinstance(keys, str):
                keys = [keys]
            for k in keys:
                buckets[k].append(rec)

        names = order if order else sorted(buckets.keys())
        rows = []
        for name in names:
            if name not in buckets:
                continue
            st = _agg_stats(buckets[name])
            rows.append(
                [
                    name,
                    f"{st['n']} (待验 {st['pending']})",
                    st["avg_3d"],
                    st["avg_5d"],
                    st["avg_10d"],
                    st["avg_r"],
                    st["free_rate"],
                    st["win_rate"],
                    st["stop_rate"],
                ]
            )
        if rows:
            lines.append(
                tabulate(
                    rows,
                    headers=["分组", "样本数", "T+3均收", "T+5均收", "T+10均收", "路径实现均R", "+2R保本解锁率", "实际胜率", "盘中止损率"],
                    tablefmt="github",
                )
            )
        else:
            lines.append("暂无样本。")
        lines.append("")

    _append_group_table(
        "一、按参与裁量统计（验证红绿灯与 Open Heat 纪律）",
        lambda r: r["participation"],
        order=["跟踪", "观察", "降权", "不宜新开", "避坑排雷"],
    )
    _append_group_table(
        "二、按大盘红绿灯环境统计",
        lambda r: r["regime"],
        order=["GREEN", "YELLOW", "RED"],
    )
    _append_group_table(
        "三、按护城河梯队统计（仅 Focus List）",
        lambda r: [r.get("moat_tier") or "CORE_MOAT"] if r["kind"] == "focus" else [],
        order=["CORE_MOAT", "EMERGING_MOAT"],
    )
    _append_group_table(
        "四、按技术形态信号统计（仅 Focus List）",
        lambda r: r.get("setups", []) if r["kind"] == "focus" else [],
    )

    lines.append("## 五、逐日复盘路径验证明细（最近 15 日倒序）\n")
    by_date: Dict[str, List[dict]] = defaultdict(list)
    for r in records:
        by_date[r["review_date"]].append(r)

    for dt in sorted(by_date.keys(), reverse=True)[:15]:
        items = by_date[dt]
        reg = items[0]["regime"]
        lines.append(f"### {dt} 复盘（大盘：{reg}）\n")
        t_rows = []
        for x in items:
            ret_str = f"{x['latest_ret']:+.2f}%" if x["latest_ret"] is not None else "待验证"
            r_str = f"{x['realized_r']:+.2f}R" if x.get("realized_r") is not None else "—"
            free_str = "🟢已推保本" if x.get("free_roll_unlocked") else ("🔴触发止损" if x.get("stop_hit") else "—")
            mfe_mae = f"{x['mfe_pct']:+.1f}% / {x['mae_pct']:+.1f}%" if x["mfe_pct"] is not None else "—"
            t_rows.append(
                [
                    x["symbol"],
                    x["participation"],
                    x.get("theme_resonance", "-"),
                    x["horizon"],
                    ret_str,
                    r_str,
                    mfe_mae,
                    free_str,
                    f"`{x['verdict']}`",
                ]
            )
        lines.append(
            tabulate(
                t_rows,
                headers=["代码", "裁量", "题材共振", "窗口", "路径净收益", "实现R", "MFE / MAE", "路径状态", "归因结论"],
                tablefmt="github",
            )
        )
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run path-aware T+3/T+5/T+10 swing backtest on archived daily reviews.")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh market data download")
    args = parser.parse_args()

    daily_files = sorted(DAILY_DIR.glob("*.json"))
    if not daily_files:
        print("No daily JSON files found in data/daily/.")
        return

    docs = []
    all_symbols = {"SPY"}
    for p in daily_files:
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("mode") != "closing":
            continue
        docs.append(doc)
        for s in doc.get("focusList", []):
            all_symbols.add(s["symbol"].upper())
        for a in doc.get("avoidWarnings", []):
            all_symbols.add(a["symbol"].upper())

    ohlcv = fetch_ohlcv_batch(
        sorted(all_symbols),
        period="1y",
        interval="1d",
        use_cache=not args.no_cache,
        cache_tag="daily1y",
    )
    spy_df = ohlcv.get("SPY")
    if spy_df is None or spy_df.empty:
        raise RuntimeError("SPY data unavailable in cache or network.")

    records: List[dict] = []
    for doc in docs:
        dt = doc["date"]
        reg = doc["regime"]["status"]
        lock_r = float(doc.get("portfolioSummary", {}).get("lockProfitR", 2.0))
        for s in doc.get("focusList", []):
            sym = s["symbol"].upper()
            df = ohlcv.get(sym)
            if df is None or df.empty:
                continue
            m = evaluate_ticker_window(df, spy_df, dt, float(s["close"]), float(s["stopPrice"]), lock_r=lock_r)
            verdict = classify_verdict(s["participation"], m)
            records.append(
                {
                    "review_date": dt,
                    "regime": reg,
                    "kind": "focus",
                    "symbol": sym,
                    "moat_tier": s.get("moatTier", "CORE_MOAT"),
                    "participation": s["participation"],
                    "theme_resonance": s.get("themeResonance", "-"),
                    "setups": s.get("setups", []),
                    "entry_close": s["close"],
                    "stop_price": s["stopPrice"],
                    "verdict": verdict,
                    **m,
                }
            )
        for a in doc.get("avoidWarnings", []):
            sym = a["symbol"].upper()
            df = ohlcv.get(sym)
            if df is None or df.empty:
                continue
            sub = df[df.index <= pd.Timestamp(dt)]
            if sub.empty:
                continue
            ref_close = float(sub["Close"].iloc[-1])
            m = evaluate_ticker_window(df, spy_df, dt, ref_close, None, lock_r=lock_r)
            verdict = classify_verdict("避坑排雷", m)
            records.append(
                {
                    "review_date": dt,
                    "regime": reg,
                    "kind": "avoid",
                    "symbol": sym,
                    "moat_tier": None,
                    "participation": "避坑排雷",
                    "theme_resonance": "避坑排雷",
                    "setups": [],
                    "entry_close": round(ref_close, 2),
                    "stop_price": None,
                    "verdict": verdict,
                    **m,
                }
            )

    history = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dates": [d["date"] for d in docs],
        "records": records,
    }
    HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    LEDGER_PATH.write_text(render_ledger_markdown(history), encoding="utf-8")

    evaled = sum(1 for r in records if r["elapsed_days"] > 0)
    print(f"[OK] Backtest history saved -> {HISTORY_PATH} ({len(records)} samples, {evaled} evaluated, {len(records) - evaled} pending)")
    print(f"[OK] Optimization ledger updated -> {LEDGER_PATH}")


if __name__ == "__main__":
    main()
