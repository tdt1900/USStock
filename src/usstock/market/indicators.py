"""Daily trend/volatility indicators, Anchored VWAPs, and swing setup detector."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add trend, volatility, and volume indicators to daily OHLCV DataFrame."""
    d = df.copy()
    close, high, low, vol = d["Close"], d["High"], d["Low"], d["Volume"]
    prev_close = close.shift(1)

    d["EMA10"] = close.ewm(span=10, adjust=False).mean()
    d["EMA20"] = close.ewm(span=20, adjust=False).mean()
    d["EMA21"] = close.ewm(span=21, adjust=False).mean()
    d["SMA10"] = close.rolling(10).mean()
    d["SMA20"] = close.rolling(20).mean()
    d["SMA50"] = close.rolling(50).mean()
    d["SMA200"] = close.rolling(200).mean()

    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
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
    sub = df.iloc[anchor_pos:]
    if sub.empty:
        return float("nan")
    vol_sum = float(sub["Volume"].sum())
    if vol_sum <= 0:
        return float("nan")
    tp = (sub["High"] + sub["Low"] + sub["Close"]) / 3.0
    return float((tp * sub["Volume"]).sum() / vol_sum)


def _avwap_entry(df: pd.DataFrame, pos: int, last_close: float) -> dict[str, Any]:
    val = compute_avwap(df, pos)
    return {
        "date": df.index[pos].strftime("%Y-%m-%d"),
        "avwap": round(val, 2),
        "diff_pct": round((last_close / val - 1.0) * 100.0, 2) if val > 0 else None,
    }


def find_anchor_avwaps(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Compute YTD, 60d Swing Low/High, and Last Event/Gap Day AVWAPs."""
    if len(df) < 20:
        return {}
    res: dict[str, dict[str, Any]] = {}
    last_close = float(df["Close"].iloc[-1])

    ytd_mask = df.index.year == df.index[-1].year
    if ytd_mask.any():
        res["YTD"] = _avwap_entry(df, int(np.argmax(ytd_mask)), last_close)

    win = min(60, len(df))
    base = len(df) - win
    sub = df.iloc[base:]
    res["SwingLow60D"] = _avwap_entry(df, base + int(np.argmin(sub["Low"].values)), last_close)
    res["SwingHigh60D"] = _avwap_entry(df, base + int(np.argmax(sub["High"].values)), last_close)

    ev_win = min(90, len(df))
    ev_off = len(df) - ev_win
    ev_sub = df.iloc[ev_off:]
    gap_cond = (ev_sub["GapPct"].abs() >= 4.0) & (ev_sub["RVOL20"] >= 1.8)
    if gap_cond.any():
        pos, tag = ev_off + int(np.where(gap_cond.values)[0][-1]), "LastEventGap"
    else:
        pos, tag = ev_off + int(np.argmax(ev_sub["Volume"].values)), "MaxVol90D"
    res[tag] = _avwap_entry(df, pos, last_close)
    return res


def _compute_rs_metrics(d: pd.DataFrame, spy_close: pd.Series, close: float) -> dict[str, Any]:
    aligned = pd.concat([d["Close"].rename("stk"), spy_close.rename("spy")], axis=1).dropna()
    out = {"rs_60": False, "rs_252": False, "rs_blue_dot": False, "rs_pct_20d": 0.0, "downside_alpha": 0.0}
    if len(aligned) < 60:
        return out
    rs = aligned["stk"] / aligned["spy"]
    rs_now = float(rs.iloc[-1])
    out["rs_60"] = rs_now >= float(rs.iloc[-60:].max()) * 0.998
    out["rs_252"] = rs_now >= float(rs.iloc[-min(252, len(rs)) :].max()) * 0.998
    out["rs_blue_dot"] = out["rs_60"] and (close < float(d["High"].iloc[-60:].max()) * 0.99)
    if len(rs) >= 21:
        out["rs_pct_20d"] = (rs_now / float(rs.iloc[-21]) - 1.0) * 100.0
    ret_df = aligned.pct_change().tail(25) * 100.0
    spy_red = ret_df[ret_df["spy"] <= -0.4]
    if not spy_red.empty:
        out["downside_alpha"] = float((spy_red["stk"] - spy_red["spy"]).mean())
    return out


def _detect_pattern_flags(d: pd.DataFrame, last: pd.Series, uptrend: bool, dist_atr: float) -> dict[str, Any]:
    close, open_p, high_p, low_p = float(last["Close"]), float(last["Open"]), float(last["High"]), float(last["Low"])
    ema10, ema20, ema21, sma50 = float(last["EMA10"]), float(last["EMA20"]), float(last["EMA21"]), float(last["SMA50"])
    adr20 = float(last["ADR20"]) if pd.notna(last["ADR20"]) else float("nan")
    adr10 = float(last["ADR10"]) if pd.notna(last["ADR10"]) else float("nan")
    adr5 = float(last["ADR5"]) if pd.notna(last["ADR5"]) else float("nan")
    rvol = float(last["RVOL20"]) if pd.notna(last["RVOL20"]) else 0.0
    pct1d = float(last["Pct1D"]) if pd.notna(last["Pct1D"]) else 0.0
    gap_pct = float(last["GapPct"]) if pd.notna(last["GapPct"]) else 0.0

    tight_ratio = (adr5 / adr20) if (pd.notna(adr20) and adr20 > 0) else 1.0
    box_lo = float(d["Low"].iloc[-10:].min())
    box_pct = ((float(d["High"].iloc[-10:].max()) / box_lo) - 1.0) * 100.0 if box_lo > 0 else 99.0
    prog_narrow = pd.notna(adr10) and pd.notna(adr20) and (adr5 <= adr10 * 1.02) and (tight_ratio <= 0.75)
    vcp_tight = uptrend and prog_narrow and pd.notna(adr20) and (box_pct <= max(adr20 * 2.3, 5.5)) and (abs(close / ema20 - 1.0) <= 0.06)
    vol_dry = bool(pd.notna(last["VolSMA20"]) and float(d["Volume"].iloc[-5:].mean()) < 0.82 * float(last["VolSMA20"]))

    last10 = d.iloc[-11:-1]
    down_days = last10[last10["Close"] < last10["Close"].shift(1).fillna(last10["Open"])]
    max_dn_vol = float(down_days["Volume"].max()) if not down_days.empty else 0.0
    pocket = (pct1d > 0.5) and (float(last["Volume"]) > max_dn_vol) and (close >= ema20 * 0.99) and (ema20 >= sma50 * 0.98) and (dist_atr <= 2.0)

    recent5 = d.iloc[-6:-1]
    dipped10 = int((recent5["Close"] < recent5["EMA10"]).sum()) >= 2
    tested20 = bool(((recent5["Close"] <= recent5["EMA20"] * 1.005) | (recent5["Low"] <= recent5["EMA20"] * 0.995)).any())
    wedge_pop = dipped10 and tested20 and (close > ema10) and (close > ema20) and (pct1d >= 1.5) and (rvol >= 1.20) and (close >= float(recent5["High"].max()) * 0.998)

    ema20_rising = ema20 > float(d["EMA20"].iloc[-6])
    held_prior5 = int((recent5["Close"] >= recent5["EMA20"] * 0.99).sum()) >= 4
    touched_ema = (low_p <= max(ema10, ema20, ema21) * 1.01) and (close >= ema20 * 0.995)
    upper_half = ((close - low_p) / max(high_p - low_p, 0.01)) >= 0.50
    ema_crossback = (not wedge_pop) and uptrend and (ema10 >= ema20 * 0.995) and ema20_rising and held_prior5 and touched_ema and (close >= open_p or upper_half) and (rvol <= 1.35) and (dist_atr <= 1.5)
    ep_gap = (gap_pct >= 5.0) and (rvol >= 1.8) and (close >= open_p * 0.98)

    return {
        "tightness_ratio": tight_ratio,
        "box10_pct": box_pct,
        "vcp_tight": vcp_tight,
        "vol_dry_up": vol_dry,
        "pocket_pivot": pocket,
        "wedge_pop": wedge_pop,
        "ema_crossback": ema_crossback,
        "ep_gap": ep_gap,
    }


def _score_and_tag(
    flags: dict[str, Any],
    rs: dict[str, Any],
    *,
    strong_uptrend: bool,
    uptrend: bool,
    above_200: bool,
    moat_tier: str | None,
    adr20: float,
    dist_atr: float,
) -> tuple[list[str], float]:
    tags: list[str] = []
    score = (18.0 if strong_uptrend else (11.0 if uptrend else 0.0)) + (5.0 if above_200 else 0.0)
    score += 8.0 if moat_tier == "CORE_MOAT" else (5.0 if moat_tier == "EMERGING_MOAT" else 0.0)
    score += 5.0 if rs["downside_alpha"] >= 0.6 else 0.0

    if flags["ep_gap"]:
        tags.append("EP跳空")
        score += 22.0
    if rs["rs_blue_dot"]:
        tags.append("RS蓝点")
        score += 22.0
    elif rs["rs_252"]:
        tags.append("RS年新高")
        score += 18.0
    elif rs["rs_60"]:
        tags.append("RS60日新高")
        score += 12.0
    if flags["wedge_pop"]:
        tags.append("WedgePop")
        score += 18.0
    elif flags["ema_crossback"]:
        tags.append("EMACrossback")
        score += 15.0
    if flags["vcp_tight"]:
        tags.append("VCP紧缩")
        score += 16.0
    if flags["pocket_pivot"]:
        tags.append("口袋支点")
        score += 10.0
    if flags["vol_dry_up"] and flags["vcp_tight"]:
        tags.append("地量")
        score += 6.0

    if pd.notna(adr20):
        score += 6.0 if 2.2 <= adr20 <= 8.0 else (-15.0 if adr20 < 2.2 else 0.0)
    score -= 18.0 if dist_atr > 2.5 else (8.0 if dist_atr > 2.0 else 0.0)
    return tags, round(score, 1)


def detect_setups(df: pd.DataFrame, spy_close: pd.Series, moat_tier: str | None = None) -> dict[str, Any]:
    """Evaluate swing setups, RS metrics, downside resilience, and composite priority score."""
    if len(df) < 60:
        return {}
    d = add_indicators(df)
    last = d.iloc[-1]
    close = float(last["Close"])
    ema10, ema20, ema21, sma50 = float(last["EMA10"]), float(last["EMA20"]), float(last["EMA21"]), float(last["SMA50"])
    sma200 = float(last["SMA200"]) if pd.notna(last["SMA200"]) else float("nan")
    atr14 = float(last["ATR14"]) if pd.notna(last["ATR14"]) else float("nan")
    adr20 = float(last["ADR20"]) if pd.notna(last["ADR20"]) else float("nan")

    uptrend = (close > ema20) and (ema20 > sma50)
    strong_uptrend = uptrend and (close > ema10) and (ema10 > ema20)
    above_200 = pd.notna(sma200) and (close > sma200)
    dist_atr = ((close - ema20) / atr14) if (pd.notna(atr14) and atr14 > 0) else 0.0

    rs = _compute_rs_metrics(d, spy_close, close)
    flags = _detect_pattern_flags(d, last, uptrend, dist_atr)
    tags, score = _score_and_tag(
        flags, rs, strong_uptrend=strong_uptrend, uptrend=uptrend,
        above_200=above_200, moat_tier=moat_tier, adr20=adr20, dist_atr=dist_atr,
    )
    from usstock.domain.strategies import detect_burst_signals

    burst = detect_burst_signals(d)
    if burst["ep_burst"] and "EP跳空" not in tags:
        tags.insert(0, "EP爆发")
        score += 24.0
    if burst["snapback_burst"]:
        tags.insert(0, "Snapback反包")
        score += 20.0

    pivot_high = round(float(d["High"].iloc[-5:].max()), 2)
    recent_low3 = float(d["Low"].tail(3).min())
    base_stop = min(recent_low3, ema20) if close > ema20 else recent_low3
    swing_stop = round(base_stop * 0.995, 2)
    if swing_stop >= close:
        swing_stop = round(close * (1.0 - (adr20 if pd.notna(adr20) else 3.0) / 100.0), 2)

    avwaps = find_anchor_avwaps(d)
    ev_key = "LastEventGap" if "LastEventGap" in avwaps else ("MaxVol90D" if "MaxVol90D" in avwaps else None)

    return {
        "close": round(close, 2),
        "pct_1d": round(float(last["Pct1D"]), 2) if pd.notna(last["Pct1D"]) else 0.0,
        "pct_5d": round(float(last["Pct5D"]), 2) if pd.notna(last["Pct5D"]) else 0.0,
        "pct_20d": round(float(last["Pct20D"]), 2) if pd.notna(last["Pct20D"]) else 0.0,
        "gap_pct": round(float(last["GapPct"]), 2) if pd.notna(last["GapPct"]) else 0.0,
        "adr20": round(adr20, 2) if pd.notna(adr20) else None,
        "atr14": round(atr14, 2) if pd.notna(atr14) else None,
        "rvol": round(float(last["RVOL20"]), 2) if pd.notna(last["RVOL20"]) else 0.0,
        "dollar_vol20_m": round(float(last["DollarVol20"]) / 1e6, 1) if pd.notna(last["DollarVol20"]) else None,
        "tightness_ratio": round(flags["tightness_ratio"], 2),
        "box10_pct": round(flags["box10_pct"], 2),
        "dist_ema20_atr": round(dist_atr, 2),
        "rs_pct_20d": round(rs["rs_pct_20d"], 2),
        "downside_alpha": round(rs["downside_alpha"], 2),
        "moat_tier": moat_tier,
        "pivot_high": pivot_high,
        "swing_stop": swing_stop,
        "event_avwap_diff": avwaps[ev_key]["diff_pct"] if ev_key else None,
        "above_20ema": bool(close > ema20),
        "above_50sma": bool(close > sma50),
        "uptrend": bool(uptrend),
        "tags": tags,
        "score": score,
        "ema10": round(ema10, 2),
        "ema20": round(ema20, 2),
        "ema21": round(ema21, 2),
        "sma10": round(float(last["SMA10"]), 2) if pd.notna(last["SMA10"]) else None,
        "sma20": round(float(last["SMA20"]), 2) if pd.notna(last["SMA20"]) else None,
        "sma50": round(sma50, 2),
        "sma200": round(sma200, 2) if pd.notna(sma200) else None,
        "avwaps": avwaps,
        "bar_pos": burst["bar_pos"],
        "ep_burst": burst["ep_burst"],
        "ep_score": burst["ep_score"],
        "snapback_burst": burst["snapback_burst"],
        "snapback_score": burst["snapback_score"],
    }
