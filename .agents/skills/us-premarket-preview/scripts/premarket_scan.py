"""US Premarket Fast Briefing: Open Positions Check, Index Futures, Focus List Check, and Premarket EP Gap Radar."""

from __future__ import annotations

import json
import sys
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from tabulate import tabulate

PROJECT_ROOT = Path(__file__).resolve().parents[4]
SHARED_SCRIPTS = PROJECT_ROOT / ".agents" / "skills" / "us-swing-review" / "scripts"
sys.path.insert(0, str(SHARED_SCRIPTS))

from common import DATA_DIR, build_stock_themes_map, load_active_universe, load_themes_config  # noqa: E402

DAILY_DIR = DATA_DIR / "daily"
POSITIONS_PATH = DATA_DIR / "positions.json"
NY_TZ = ZoneInfo("America/New_York")

FUTURES_MAP = {
    "ES=F": "标普500期货",
    "NQ=F": "纳斯达克100期货",
    "RTY=F": "罗素2000期货",
    "^VIX": "恐慌指数 VIX",
    "^TNX": "10年美债收益率",
    "CL=F": "WTI 原油",
    "GC=F": "COMEX 黄金",
    "BTC-USD": "比特币 BTC",
}


def load_latest_daily() -> dict | None:
    files = sorted(DAILY_DIR.glob("*.json"))
    for p in reversed(files):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("mode") == "closing":
                return d
        except Exception:
            continue
    return None


def load_open_positions() -> tuple[list[dict], float]:
    if not POSITIONS_PATH.exists():
        return [], 2.0
    try:
        doc = json.loads(POSITIONS_PATH.read_text(encoding="utf-8"))
        return doc.get("positions", []), float(doc.get("lockProfitR", 2.0))
    except Exception:
        return [], 2.0


def extract_regular_vs_ext_move(df: pd.DataFrame, is_equity: bool = True) -> dict | None:
    """Compute latest extended/intraday price strictly anchored to 16:00 ET regular session close."""
    if df is None or df.empty:
        return None
    d = df.copy()
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = [c[0] for c in d.columns]
    d = d.dropna(subset=["Close"])
    if len(d) < 2:
        return None

    if d.index.tz is not None:
        d.index = d.index.tz_convert(NY_TZ)
    else:
        d.index = d.index.tz_localize(NY_TZ)

    last_price = float(d["Close"].iloc[-1])
    last_ts = d.index[-1]

    if is_equity:
        # Regular US session 15m bars fall in [09:30, 15:59] ET (the 15:45 bar closes at 16:00 ET)
        reg_mask = (d.index.time >= time(9, 30)) & (d.index.time <= time(15, 59))
        reg_bars = d[reg_mask]
        if last_ts.time() < time(16, 0):
            # In premarket or regular session: reference is prior trading day's 16:00 ET close
            prior_reg = reg_bars[reg_bars.index.date < last_ts.date()]
        else:
            # In after-hours (>=16:00 ET): reference is today's 16:00 ET regular close
            prior_reg = reg_bars[reg_bars.index.date <= last_ts.date()]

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


def fetch_latest_move(symbols: list[str], is_equity: bool = True) -> dict[str, dict]:
    """Fetch 5d 15m prepost bars to get latest price vs true 16:00 ET regular close."""
    out: dict[str, dict] = {}
    if not symbols:
        return out
    try:
        raw = yf.download(
            tickers=symbols,
            period="5d",
            interval="15m",
            prepost=True,
            group_by="ticker",
            auto_adjust=True,
            threads=True,
            progress=False,
        )
    except Exception:
        return out
    if raw is None or raw.empty:
        return out

    single = len(symbols) == 1
    top_levels = set() if single else set(raw.columns.get_level_values(0))
    for sym in symbols:
        try:
            sub = raw if single else (raw[sym] if sym in top_levels else None)
            parsed = extract_regular_vs_ext_move(sub, is_equity=is_equity)
            if parsed is not None:
                out[sym] = parsed
        except Exception:
            continue
    return out


def main() -> None:
    print(f"## 美股盘前极速简报 ({datetime.now().strftime('%Y-%m-%d %H:%M')})\n")

    # 0. Open Positions Premarket Check (Priority #1 for solo trader)
    positions, lock_r = load_open_positions()
    if positions:
        pos_syms = [str(p["symbol"]).upper() for p in positions]
        pos_quotes = fetch_latest_move(pos_syms, is_equity=True)
        print("### 0. 当前持仓盘前风控体检（优先处理手上的票）")
        p_rows = []
        for p in positions:
            sym = str(p["symbol"]).upper()
            entry = float(p["entryPrice"])
            stop = float(p["stopPrice"])
            init_stop = float(p.get("initialStop") or stop)
            risk_ps = abs(entry - init_stop) if abs(entry - init_stop) > 0 else entry * 0.03
            is_free = stop >= entry
            state_str = "🟢无风险" if is_free else "🔴有风险"
            q = pos_quotes.get(sym)
            if q:
                cur_p = q["price"]
                r_now = (cur_p - entry) / risk_ps
                if cur_p <= stop:
                    act = "🚨 跌破止损位！盯开盘 5m 确认离场"
                elif not is_free and r_now >= lock_r:
                    act = f"🎯 已达 +{r_now:.1f}R！开盘减仓1/3~1/2并推保本(${entry:.2f})"
                elif is_free:
                    act = "✅ 无风险底仓，忽略波动继续持有"
                else:
                    act = f"持有观察 (浮盈 {r_now:+.1f}R)"
                p_rows.append([sym, state_str, f"${entry:.2f}", f"${stop:.2f}", f"${cur_p:.2f} ({q['chg_pct']:+.2f}%)", act])
            else:
                p_rows.append([sym, state_str, f"${entry:.2f}", f"${stop:.2f}", "N/A", "未获取到盘前报价"])
        print(tabulate(p_rows, headers=["代码", "风险状态", "成本价", "当前止损", "盘前价(vs昨收16:00)", "盘前决策提示"], tablefmt="github"))
        print()

    # 1. Futures & Macro
    fut_syms = list(FUTURES_MAP.keys())
    fut_data = fetch_latest_move(fut_syms, is_equity=False)
    fut_rows = []
    for sym, name in FUTURES_MAP.items():
        info = fut_data.get(sym)
        if info:
            fut_rows.append([sym, name, f"{info['price']:.2f}", f"{info['chg_pct']:+.2f}%", info["ts"]])
        else:
            fut_rows.append([sym, name, "N/A", "N/A", "-"])
    print("### 1. 隔夜期货与宏观资产")
    print(tabulate(fut_rows, headers=["代码", "资产", "最新价", "变动%", "更新时间"], tablefmt="github"))

    # 2. Yesterday Focus List Premarket Check
    latest = load_latest_daily()
    themes_map = build_stock_themes_map(load_themes_config())
    if latest:
        fl = latest.get("focusList", [])
        fl_syms = [x["symbol"].upper() for x in fl]
        fl_quotes = fetch_latest_move(fl_syms, is_equity=True)
        print(f"\n### 2. 上一交易日 ({latest['date']} | {latest['regime']['status']}) Focus List 盘前承接")
        fl_rows = []
        for item in fl:
            sym = item["symbol"].upper()
            q = fl_quotes.get(sym)
            if q:
                gap = (q["price"] / float(item["close"]) - 1.0) * 100.0
                adr = float(item.get("adr20Pct") or 3.0)
                if q["price"] <= float(item["stopPrice"]):
                    verdict = "⚠️ 跌破预设止损，取消条件单"
                elif gap >= adr * 0.8:
                    verdict = "⚠️ 盘前跳空过大，勿追高(防Stop-Limit滑点)"
                elif gap >= 0.5:
                    verdict = "✅ 温和偏强，保留ToS突破条件单"
                elif gap <= -1.5:
                    verdict = "观察均线回踩承接（勿急接）"
                else:
                    verdict = "✅ 平开附近，按原计划执行"
                fl_rows.append(
                    [sym, item["participation"], f"${item['close']:.2f}", f"${q['price']:.2f}", f"{gap:+.2f}%", f"{q['ext_vol']:,}", f"${item['stopPrice']:.2f}", verdict]
                )
            else:
                fl_rows.append([sym, item["participation"], f"${item['close']:.2f}", "N/A", "N/A", "-", f"${item['stopPrice']:.2f}", "未获取到盘前价"])
        print(tabulate(fl_rows, headers=["代码", "裁量", "16:00昨收", "最新盘前", "总跳空%", "盘后+盘前量", "预设止损", "盘前初判"], tablefmt="github"))

    # 3. Top-100 Premarket EP Gap Radar (with volume filter >= 10,000 shares to eliminate phantom ticks)
    tickers, _ = load_active_universe()
    print("\n### 3. Top 100 盘前 EP 跳空雷达（|跳空| ≥ 4.0% 且扩展时段成交 ≥ 1万股）")
    ep_quotes = fetch_latest_move(tickers, is_equity=True)
    ep_hits = []
    for sym, q in ep_quotes.items():
        if abs(q["chg_pct"]) >= 4.0 and q["ext_vol"] >= 10_000:
            th = "/".join(themes_map.get(sym, [])[:2]) or "未分类"
            direction = "🚀 EP向上跳空" if q["chg_pct"] > 0 else "🔻 向下跳空"
            ep_hits.append([sym, th, direction, f"${q['ref_close']:.2f}", f"${q['price']:.2f}", f"{q['chg_pct']:+.2f}%", f"{q['ext_vol']:,}"])
    ep_hits.sort(key=lambda r: abs(float(r[5].replace("%", ""))), reverse=True)
    if ep_hits:
        print(tabulate(ep_hits[:15], headers=["代码", "所属题材", "方向", "16:00昨收", "最新盘前", "跳空%", "扩展成交量"], tablefmt="github"))
    else:
        print("当前暂无满足量能过滤（≥1万股）且 |跳空| ≥ 4.0% 的盘前异动（或处于休市时段）。")


if __name__ == "__main__":
    main()
