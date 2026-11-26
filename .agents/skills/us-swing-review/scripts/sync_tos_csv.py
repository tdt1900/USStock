"""Sync open positions, working stop orders, and closed trade history from thinkorswim Account Statement CSV."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from tabulate import tabulate

from common import DATA_DIR, JOURNALS_DIR

POSITIONS_PATH = DATA_DIR / "positions.json"


def _parse_money(val: str) -> Optional[float]:
    if not val:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(val).replace("(", "-").replace(")", ""))
    if not cleaned or cleaned in ("-", "."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_tos_statement_text(raw_text: str) -> dict:
    """Parse thinkorswim Account Statement CSV sections: Account Summary, Equities, Working Orders, Trade History."""
    lines = raw_text.splitlines()
    net_liq: Optional[float] = None
    equities: List[dict] = []
    working_stops: Dict[str, float] = {}
    trade_fills: List[dict] = []

    section = ""
    headers: List[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            section = ""
            headers = []
            continue

        # Detect ToS section titles
        if stripped in ("Account Summary", "Equities", "Working Orders", "Account Trade History"):
            section = stripped
            headers = []
            continue

        row = next(csv.reader(io.StringIO(line)))
        row_clean = [c.strip() for c in row]

        if section == "Account Summary" or "Net Liquidating Value" in stripped:
            if "Net Liquidating Value" in stripped and "," in stripped:
                after_key = stripped.split("Net Liquidating Value", 1)[1].lstrip(",").strip().strip('"')
                val = _parse_money(after_key)
                if val and val > 0:
                    net_liq = val
            else:
                for idx, cell in enumerate(row_clean):
                    if "Net Liquidating Value" in cell and idx + 1 < len(row_clean):
                        val = _parse_money(row_clean[idx + 1])
                        if val and val > 0:
                            net_liq = val

        elif section == "Equities":
            if not headers:
                if "Symbol" in row_clean and "Qty" in row_clean:
                    headers = row_clean
                continue
            if len(row_clean) < len(headers):
                continue
            rec = dict(zip(headers, row_clean))
            sym = rec.get("Symbol", "").upper().strip()
            qty = _parse_money(rec.get("Qty", ""))
            trade_p = _parse_money(rec.get("Trade Price", "")) or _parse_money(rec.get("Mark", ""))
            if sym and sym.isalpha() and qty and qty > 0 and trade_p and trade_p > 0:
                equities.append({"symbol": sym, "shares": int(round(qty)), "entryPrice": round(trade_p, 2)})

        elif section == "Working Orders":
            if not headers:
                if "Symbol" in row_clean and "Side" in row_clean:
                    headers = row_clean
                continue
            if len(row_clean) < len(headers):
                continue
            rec = dict(zip(headers, row_clean))
            side = rec.get("Side", "").upper()
            sym = rec.get("Symbol", "").upper().strip()
            ord_type = rec.get("Order Type", "").upper()
            asset_type = rec.get("Type", "STOCK").upper()
            price = _parse_money(rec.get("PRICE", "") or rec.get("Price", ""))
            if side == "SELL" and asset_type in ("STOCK", "ETF", "") and ("STP" in ord_type or "TRAIL" in ord_type) and sym and price and price > 0:
                # Keep highest protective stop if multiple partial stops exist
                working_stops[sym] = max(working_stops.get(sym, 0.0), round(price, 2))

        elif section == "Account Trade History":
            if not headers:
                if "Symbol" in row_clean and "Side" in row_clean and "Price" in row_clean:
                    headers = row_clean
                continue
            if len(row_clean) < len(headers):
                continue
            rec = dict(zip(headers, row_clean))
            sym = rec.get("Symbol", "").upper().strip()
            side = rec.get("Side", "").upper()
            qty = _parse_money(rec.get("Qty", ""))
            price = _parse_money(rec.get("Net Price", "") or rec.get("Price", ""))
            exec_time = rec.get("Exec Time", "")
            asset_type = rec.get("Type", "STOCK").upper()
            if sym and side in ("BUY", "SELL") and asset_type in ("STOCK", "ETF", "") and qty and price:
                trade_fills.append(
                    {
                        "exec_time": exec_time,
                        "symbol": sym,
                        "side": side,
                        "qty": abs(int(round(qty))),
                        "price": round(price, 4),
                    }
                )

    return {
        "net_liq": net_liq,
        "equities": equities,
        "working_stops": working_stops,
        "trade_fills": trade_fills,
    }


def merge_tos_into_positions(existing_cfg: dict, parsed: dict, default_stop_pct: float = 0.035) -> Tuple[dict, List[str]]:
    """Merge parsed ToS Equities + Working Stops into positions.json structure."""
    warnings: List[str] = []
    out = dict(existing_cfg)
    out["updatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if parsed.get("net_liq"):
        out["accountEquity"] = round(float(parsed["net_liq"]), 2)

    prev_by_sym = {str(p["symbol"]).upper(): p for p in existing_cfg.get("positions", [])}
    stops_map = parsed.get("working_stops", {})
    new_positions = []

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
            warnings.append(f"⚠️ {sym}: ToS 未挂止损单！已按 -{default_stop_pct*100:.1f}% 暂填保护位 ${stop:.2f}，请立即在 ToS 补挂 STP 单！")

        init_stop = float(prev.get("initialStop") or (stop if stop < entry else round(entry * (1.0 - default_stop_pct), 2)))
        new_positions.append(
            {
                "symbol": sym,
                "shares": eq["shares"],
                "entryPrice": entry,
                "stopPrice": stop,
                "initialStop": init_stop,
                "entryDate": prev.get("entryDate") or datetime.now().strftime("%Y-%m-%d"),
                "notes": prev.get("notes", "Synced from thinkorswim CSV"),
            }
        )

    out["positions"] = new_positions
    return out, warnings


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync open positions & stops from thinkorswim Account Statement CSV.")
    parser.add_argument("csv_path", help="Path to exported YYYY-MM-DD-AccountStatement.csv from thinkorswim")
    parser.add_argument("--out", default=str(POSITIONS_PATH), help="Target positions.json path")
    args = parser.parse_args()

    src = Path(args.csv_path)
    if not src.exists():
        raise FileNotFoundError(f"ToS CSV file not found: {src}")

    raw_text = src.read_text(encoding="utf-8-sig", errors="replace")
    parsed = parse_tos_statement_text(raw_text)

    out_path = Path(args.out)
    existing = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {
        "accountEquity": 100000.0,
        "defaultRiskPct": 0.85,
        "maxOpenHeatPct": 3.0,
        "maxSinglePosPct": 30.0,
        "lockProfitR": 2.0,
        "positions": [],
    }
    updated, warnings = merge_tos_into_positions(existing, parsed)
    out_path.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] Synced {len(updated['positions'])} equity position(s) -> {out_path}")
    print(f"- Account Equity: ${updated['accountEquity']:,.2f}")
    if updated["positions"]:
        rows = [
            [
                p["symbol"],
                p["shares"],
                f"${p['entryPrice']:.2f}",
                f"${p['stopPrice']:.2f}",
                "🟢无风险" if p["stopPrice"] >= p["entryPrice"] else "🔴有风险",
            ]
            for p in updated["positions"]
        ]
        print(tabulate(rows, headers=["代码", "股数", "成本均价", "识别止损价", "状态"], tablefmt="github"))
    for w in warnings:
        print(f"  {w}")


if __name__ == "__main__":
    main()
