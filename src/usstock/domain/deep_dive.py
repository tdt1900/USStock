"""Single-ticker deep-dive swing diagnosis (65m structure, earnings, Free-Roll check, interactive ToS OCO)."""

from __future__ import annotations

import time as time_mod
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from usstock.core.io import CACHE_DIR, read_json
from usstock.domain.positions import evaluate_portfolio, load_positions_config
from usstock.domain.tos import build_tos_order_plan
from usstock.domain.universe import build_moat_map, build_sector_map, build_stock_themes_map, load_themes_config, load_universe_config
from usstock.market.calendar import get_us_session_cache_key, ny_today_str
from usstock.market.earnings import fetch_earnings_dates_map, fetch_earnings_days_map
from usstock.market.indicators import detect_setups
from usstock.market.quotes import fetch_ohlcv_batch, flatten_ohlcv_columns


_CACHE_65M: dict[str, tuple[str, float, str]] = {}


def fetch_65m_summary(symbol: str) -> str:
    """Build true 65-minute bars (6 bars per 390-min US session) from 5-minute intraday data with cache."""
    sym = symbol.upper().strip()
    sess_date, phase = get_us_session_cache_key()
    ttl = 300.0 if phase == "intraday" else 21600.0
    hit = _CACHE_65M.get(sym)
    if hit and hit[0] == f"{sess_date}:{phase}" and (time_mod.monotonic() - hit[1]) < ttl:
        return hit[2]
    try:
        df5 = yf.download(symbol, period="15d", interval="5m", auto_adjust=True, progress=False)
        if df5 is None or df5.empty:
            return "暂无法获取日内 5m 数据（使用日线结构）。"
        df5 = flatten_ohlcv_columns(df5)
        if df5.index.tz is not None:
            df5 = df5.tz_convert("America/New_York")
        df5 = df5.between_time("09:30", "15:59")
        if df5.empty:
            return "无常规交易时段日内数据。"
        bars = []
        for day, grp in df5.groupby(df5.index.date):
            start_ts = pd.Timestamp(f"{day} 09:30:00", tz=grp.index.tz)
            bucket = np.clip(((grp.index - start_ts).total_seconds() // 60).astype(int) // 65, 0, 5)
            for _, bg in grp.groupby(bucket):
                bars.append({"dt": bg.index[-1], "High": float(bg["High"].max()), "Low": float(bg["Low"].min()), "Close": float(bg["Close"].iloc[-1])})
        df65 = pd.DataFrame(bars).set_index("dt")
        if len(df65) < 25:
            return "65 分钟 K 线数量不足。"
        ema10 = float(df65["Close"].ewm(span=10, adjust=False).mean().iloc[-1])
        ema20 = float(df65["Close"].ewm(span=20, adjust=False).mean().iloc[-1])
        last_c = float(df65["Close"].iloc[-1])
        struct = "65m 多头排列 (>10E>20E)" if (last_c > ema10 > ema20) else ("65m 均线回踩测试" if last_c >= ema20 * 0.995 else "65m 跌破 20EMA 偏弱")
        summary = f"{struct} | 现价 ${last_c:.2f} | 65m-10E=${ema10:.2f}, 20E=${ema20:.2f}"
        _CACHE_65M[sym] = (f"{sess_date}:{phase}", time_mod.monotonic(), summary)
        return summary
    except Exception as exc:
        return f"65m 结构跳过 ({exc})"


def fetch_next_earnings(symbol: str) -> str:
    """Format next earnings date from the daily cached earnings map (no duplicate Yahoo call)."""
    sym = symbol.upper().strip()
    dates_map = fetch_earnings_dates_map([sym], use_cache=True)
    d_str = dates_map.get(sym)
    if not d_str:
        return "未获取到明确财报日期"
    try:
        days = (pd.Timestamp(d_str) - pd.Timestamp(ny_today_str())).days
        if days < 0:
            return f"{d_str} (已过 {abs(days)} 天)"
        warn = " ⚠️(≤7天无≥8%安全垫勿裸赌!)" if 0 <= days <= 7 else ""
        return f"{d_str} (距今约 {days} 天){warn}"
    except Exception:
        return d_str


def estimate_price_cycle(info: dict[str, Any]) -> str:
    if info["dist_ema20_atr"] >= 2.5:
        return "Exhaustion Extension (力竭延伸 · 严禁追高)"
    if "WedgePop" in info["tags"]:
        return "Wedge Pop (楔形弹出 · 右侧转折窗口)"
    if "EMACrossback" in info["tags"]:
        return "EMA Crossback (多头均线缩量回踩)"
    if "VCP紧缩" in info["tags"]:
        return "VCP Tight Contraction (收敛蓄势)"
    if info["uptrend"]:
        return "Stage 2 上升趋势延续期"
    return "震荡/弱势结构（暂不追多）"


def analyze_ticker(
    symbol: str,
    *,
    entry: float | None = None,
    stop: float | None = None,
    risk_pct: float | None = None,
    equity: float | None = None,
    include_intraday: bool = True,
    ignore_gates: bool = False,
) -> dict[str, Any]:
    """Return full structured deep-dive payload for CLI and Portal Stock Drawer."""
    sym = symbol.upper().strip()
    u_cfg = load_universe_config()
    moat_map = build_moat_map(u_cfg)
    sector_map = build_sector_map(u_cfg)
    themes_map = build_stock_themes_map(load_themes_config())
    pos_cfg = load_positions_config()

    ohlcv = fetch_ohlcv_batch(["SPY", sym], period="1y", interval="1d", use_cache=True, cache_tag="daily1y")
    spy_df, df = ohlcv.get("SPY"), ohlcv.get(sym)
    if spy_df is None or spy_df.empty or df is None or len(df) < 60:
        raise ValueError(f"无法获取 {sym} 足够的历史日线数据（需 ≥60 个交易日）。")

    cached_reg = read_json(CACHE_DIR / "latest_regime.json", default={}) or {}
    raw_reg = cached_reg.get("regime")
    if isinstance(raw_reg, dict):
        regime_status = str(raw_reg.get("status") or "YELLOW").upper()
    elif isinstance(raw_reg, str) and raw_reg.strip():
        head = raw_reg.strip().split()[0].upper()
        regime_status = head if head in ("GREEN", "YELLOW", "RED") else "YELLOW"
    else:
        regime_status = "YELLOW"
    e_map = fetch_earnings_days_map([sym], use_cache=True) if include_intraday else {}

    info = detect_setups(df, spy_df["Close"], moat_tier=moat_map.get(sym))
    port_eval = evaluate_portfolio(pos_cfg, ohlcv, spy_df["Close"], regime_status=regime_status, earnings_days_map=e_map)
    ps = port_eval["summary"]
    held = next((p for p in port_eval["positions"] if p["symbol"] == sym), None)

    eff_equity = equity or float(pos_cfg.get("accountEquity", 100000.0))
    eff_risk = risk_pct if risk_pct is not None else float(pos_cfg.get("defaultRiskPct", 0.85))
    allow_open = True if ignore_gates else bool(ps["canOpenNew"])
    rem_heat = None if ignore_gates else float(ps["remainingHeatPct"])
    tos_plan = build_tos_order_plan(
        symbol=sym,
        close=info["close"],
        adr20_pct=info["adr20"] or 3.0,
        dist_ema20_atr=info["dist_ema20_atr"],
        ema10=info["ema10"],
        ema20=info["ema20"],
        pivot_high=info["pivot_high"],
        stop_price=stop or info["swing_stop"],
        equity=eff_equity,
        risk_pct=eff_risk,
        remaining_heat_pct=rem_heat,
        max_single_pos_pct=float(pos_cfg.get("maxSinglePosPct", 30.0)),
        lock_profit_r=float(pos_cfg.get("lockProfitR", 2.0)),
        can_open_new=allow_open,
        custom_entry=entry,
    )

    return {
        "symbol": sym,
        "sector": sector_map.get(sym, "未分类"),
        "moatTier": moat_map.get(sym, "UNCLASSIFIED"),
        "themes": themes_map.get(sym, []),
        "priceCycle": estimate_price_cycle(info),
        "intraday65m": fetch_65m_summary(sym) if include_intraday else "已跳过 65m",
        "nextEarnings": fetch_next_earnings(sym) if include_intraday else "已跳过财报查询",
        "metrics": info,
        "heldPosition": held,
        "tosOrder": tos_plan,
        "gateStatus": regime_status,
        "gateNote": ps["gateNote"],
        "canOpenNew": allow_open,
        "accountEquity": eff_equity,
        "riskPct": eff_risk,
    }
