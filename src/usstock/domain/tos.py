"""thinkorswim (ToS) 1st-Triggers-OCO order builder, watchlist exporter, and Account Statement CSV parser."""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from usstock.core.io import CACHE_DIR


def build_tos_order_plan(
    symbol: str,
    close: float,
    adr20_pct: float,
    dist_ema20_atr: float,
    ema10: float,
    ema20: float,
    pivot_high: float | None = None,
    stop_price: float | None = None,
    equity: float = 100000.0,
    risk_pct: float = 0.85,
    remaining_heat_pct: float | None = None,
    max_single_pos_pct: float = 30.0,
    lock_profit_r: float = 2.0,
    can_open_new: bool = True,
    custom_entry: float | None = None,
) -> dict[str, Any]:
    """Build exact thinkorswim 1st-Triggers-OCO order strings and position sizing."""
    sym = symbol.upper().strip()
    adr_pct = adr20_pct if (adr20_pct and adr20_pct > 0) else 3.0

    if custom_entry and custom_entry > 0:
        order_mode = "PULLBACK_LIMIT" if custom_entry < close else "BREAKOUT_STP_LMT"
        entry = round(custom_entry, 2)
        stop = round(stop_price if (stop_price and stop_price < entry) else entry * (1.0 - adr_pct / 100.0), 2)
        limit_cap = entry if order_mode == "PULLBACK_LIMIT" else round(entry + max(0.05, 0.25 * (entry * adr_pct / 100.0)), 2)
    elif dist_ema20_atr >= 2.0:
        order_mode = "PULLBACK_LIMIT"
        entry = round((ema10 + ema20) / 2.0, 2)
        if entry >= close:
            entry = round(close * (1.0 - 0.5 * adr_pct / 100.0), 2)
        raw_stop = min(stop_price or ema20, ema20 * 0.988)
        stop = round(min(raw_stop, entry * (1.0 - 0.85 * adr_pct / 100.0)), 2)
        limit_cap = entry
    else:
        order_mode = "BREAKOUT_STP_LMT"
        trig_base = max(close, pivot_high) if (pivot_high and pivot_high <= close * 1.025) else close
        entry = round(trig_base + 0.05, 2)
        stop = round(stop_price if (stop_price and stop_price < entry) else entry * (1.0 - adr_pct / 100.0), 2)
        limit_cap = round(entry + max(0.05, 0.25 * (entry * adr_pct / 100.0)), 2)

    risk_ps = max(0.01, round(entry - stop, 2))
    stop_pct = (risk_ps / entry) * 100.0 if entry > 0 else adr_pct
    stop_vs_adr = round(stop_pct / adr_pct, 2) if adr_pct > 0 else 1.0

    eff_risk_pct = max(0.0, min(risk_pct, remaining_heat_pct) if remaining_heat_pct is not None else risk_pct)
    if not can_open_new or eff_risk_pct < 0.20:
        shares = 0
    else:
        raw_shares = math.floor((equity * (eff_risk_pct / 100.0)) / risk_ps)
        max_pos_shares = math.floor((equity * (max_single_pos_pct / 100.0)) / entry) if entry > 0 else 0
        shares = max(0, min(raw_shares, max_pos_shares))

    target_lock = round(entry + lock_profit_r * risk_ps, 2)
    target_3r = round(entry + 3.0 * risk_ps, 2)
    if shares <= 0:
        return {
            "orderMode": "OBSERVE_ONLY",
            "shares": 0,
            "entryTrigger": entry,
            "limitCap": limit_cap,
            "stopPrice": stop,
            "stopVsAdr": f"{stop_vs_adr:.2f}x ADR",
            "lockTargetPrice": target_lock,
            "target3R": target_3r,
            "positionPct": 0.0,
            "riskPct": 0.0,
            "primaryClipboard": f"# 观察备选 {sym}: 暂不开新仓（大盘红灯或 3.0% Open Heat 已满）",
            "ocoStopLeg": "",
            "ocoLockLeg": "",
            "freeRollNote": f"待风险阀门解锁后，关注 ${entry:.2f} 触发、止损 ${stop:.2f}",
        }

    scale_qty = max(1, shares // 2) if shares >= 2 else 0
    runner_qty = shares - scale_qty
    primary_clip = (
        f"BUY +{shares} {sym} @{entry:.2f} LMT GTC"
        if order_mode == "PULLBACK_LIMIT"
        else f"BUY +{shares} {sym} @{limit_cap:.2f} STP {entry:.2f} GTC"
    )
    stop_leg = f"SELL -{shares} {sym} @{stop:.2f} STP GTC"
    if scale_qty > 0:
        lock_leg = f"SELL -{scale_qty} {sym} @{target_lock:.2f} LMT GTC"
        free_note = f"触及 +{lock_profit_r:.1f}R (${target_lock:.2f}) 自动减仓 {scale_qty} 股锁利，余 {runner_qty} 股止损改至 ${entry:.2f} 解锁无风险！"
    else:
        lock_leg = f"ALERT {sym} >= ${target_lock:.2f} -> 改止损至保本 ${entry:.2f}"
        free_note = f"高价股单手 1 股：涨至 +{lock_profit_r:.1f}R (${target_lock:.2f}) 直接将止损上移至成本 ${entry:.2f} 无风险持仓。"

    return {
        "orderMode": order_mode,
        "shares": shares,
        "entryTrigger": entry,
        "limitCap": limit_cap,
        "stopPrice": stop,
        "stopVsAdr": f"{stop_vs_adr:.2f}x ADR",
        "lockTargetPrice": target_lock,
        "target3R": target_3r,
        "positionPct": round((shares * entry / equity) * 100.0, 1) if equity > 0 else 0.0,
        "riskPct": round((shares * risk_ps / equity) * 100.0, 2) if equity > 0 else 0.0,
        "primaryClipboard": primary_clip,
        "ocoStopLeg": stop_leg,
        "ocoLockLeg": lock_leg,
        "freeRollNote": free_note,
    }


def export_tos_watchlist(held_symbols: Iterable[str], focus_symbols: Iterable[str], out_path: Path | None = None) -> Path:
    target = out_path or (CACHE_DIR / "tos_watchlist.txt")
    ordered = list(dict.fromkeys([str(s).upper().strip() for s in list(held_symbols) + list(focus_symbols) if str(s).strip()]))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(ordered) + ("\n" if ordered else ""), encoding="utf-8")
    return target


def _parse_money(val: str) -> float | None:
    if not val:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(val).replace("(", "-").replace(")", ""))
    if not cleaned or cleaned in ("-", "."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_net_liq(stripped: str, row_clean: list[str]) -> float | None:
    if "Net Liquidating Value" not in stripped:
        return None
    if "," in stripped:
        val = _parse_money(stripped.split("Net Liquidating Value", 1)[1].lstrip(",").strip().strip('"'))
        if val and val > 0:
            return val
    for idx, cell in enumerate(row_clean):
        if "Net Liquidating Value" in cell and idx + 1 < len(row_clean):
            val = _parse_money(row_clean[idx + 1])
            if val and val > 0:
                return val
    return None


def parse_tos_statement_text(raw_text: str) -> dict[str, Any]:
    """Parse thinkorswim Account Statement CSV sections: Account Summary, Equities, Working Orders, Trade History."""
    net_liq: float | None = None
    equities: list[dict[str, Any]] = []
    working_stops: dict[str, float] = {}
    trade_fills: list[dict[str, Any]] = []
    section, headers = "", []

    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            section, headers = "", []
            continue
        if stripped in ("Account Summary", "Equities", "Working Orders", "Account Trade History"):
            section, headers = stripped, []
            continue
        row_clean = [c.strip() for c in next(csv.reader(io.StringIO(line)))]
        if section == "Account Summary" or "Net Liquidating Value" in stripped:
            liq = _extract_net_liq(stripped, row_clean)
            if liq:
                net_liq = liq
        elif section == "Equities":
            if not headers:
                headers = row_clean if ("Symbol" in row_clean and "Qty" in row_clean) else []
                continue
            if len(row_clean) >= len(headers):
                rec = dict(zip(headers, row_clean, strict=False))
                sym = rec.get("Symbol", "").upper().strip()
                qty = _parse_money(rec.get("Qty", ""))
                tp = _parse_money(rec.get("Trade Price", "")) or _parse_money(rec.get("Mark", ""))
                if sym and re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,11}", sym) and qty and qty > 0 and tp and tp > 0:
                    shares_val = int(round(qty)) if abs(qty - round(qty)) < 1e-4 else round(qty, 4)
                    equities.append({"symbol": sym, "shares": shares_val, "entryPrice": round(tp, 2)})
        elif section == "Working Orders":
            if not headers:
                headers = row_clean if ("Symbol" in row_clean and "Side" in row_clean) else []
                continue
            if len(row_clean) >= len(headers):
                rec = dict(zip(headers, row_clean, strict=False))
                sym = rec.get("Symbol", "").upper().strip()
                price = _parse_money(rec.get("PRICE", "") or rec.get("Price", ""))
                if (
                    rec.get("Side", "").upper() == "SELL"
                    and rec.get("Type", "STOCK").upper() in ("STOCK", "ETF", "")
                    and ("STP" in rec.get("Order Type", "").upper() or "TRAIL" in rec.get("Order Type", "").upper())
                    and sym
                    and price
                    and price > 0
                ):
                    working_stops[sym] = max(working_stops.get(sym, 0.0), round(price, 2))
        elif section == "Account Trade History":
            if not headers:
                headers = row_clean if ("Symbol" in row_clean and "Side" in row_clean and "Price" in row_clean) else []
                continue
            if len(row_clean) >= len(headers):
                rec = dict(zip(headers, row_clean, strict=False))
                sym = rec.get("Symbol", "").upper().strip()
                side = rec.get("Side", "").upper()
                qty = _parse_money(rec.get("Qty", ""))
                price = _parse_money(rec.get("Net Price", "") or rec.get("Price", ""))
                if sym and side in ("BUY", "SELL") and rec.get("Type", "STOCK").upper() in ("STOCK", "ETF", "") and qty and price:
                    trade_fills.append({"exec_time": rec.get("Exec Time", ""), "symbol": sym, "side": side, "qty": abs(int(round(qty))), "price": round(price, 4)})

    return {"net_liq": net_liq, "equities": equities, "working_stops": working_stops, "trade_fills": trade_fills}


def merge_tos_into_positions(
    existing_cfg: dict[str, Any], parsed: dict[str, Any], default_stop_pct: float = 0.035
) -> tuple[dict[str, Any], list[str]]:
    """Merge parsed ToS Equities + Working Stops into positions.json structure."""
    warnings: list[str] = []
    out = dict(existing_cfg)
    out["updatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if parsed.get("net_liq"):
        out["accountEquity"] = round(float(parsed["net_liq"]), 2)

    prev_by_sym = {str(p["symbol"]).upper(): p for p in existing_cfg.get("positions", [])}
    stops_map = parsed.get("working_stops", {})
    new_positions: list[dict[str, Any]] = []

    for eq in parsed.get("equities", []):
        sym = eq["symbol"]
        prev = prev_by_sym.get(sym, {})
        entry = eq["entryPrice"]
        if sym in stops_map:
            stop = stops_map[sym]
        elif prev.get("stopPrice"):
            stop = float(prev["stopPrice"])
            warnings.append(f"{sym}: ToS 未检出活跃 STP 止损挂单，沿用本地已记录止损 ${stop:.2f}")
        else:
            stop = round(entry * (1.0 - default_stop_pct), 2)
            warnings.append(f"⚠️ {sym}: ToS 未挂止损单！已按 -{default_stop_pct*100:.1f}% 暂填保护位 ${stop:.2f}")
        init_stop = float(prev.get("initialStop") or (stop if stop < entry else round(entry * (1.0 - default_stop_pct), 2)))
        new_positions.append(
            {
                "symbol": sym,
                "shares": eq["shares"],
                "entryPrice": entry,
                "stopPrice": stop,
                "initialStop": init_stop,
                "entryDate": prev.get("entryDate") or datetime.now().strftime("%Y-%m-%d"),
                "note": prev.get("note") or prev.get("notes") or "Synced from thinkorswim CSV",
            }
        )

    out["positions"] = new_positions
    return out, warnings
