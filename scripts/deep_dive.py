#!/usr/bin/env python3
"""Single-ticker deep-dive diagnosis & thinkorswim OCO calculator CLI."""

from __future__ import annotations

import argparse
import json

from usstock.domain.deep_dive import analyze_ticker


def main() -> None:
    parser = argparse.ArgumentParser(description="Deep-dive swing diagnosis & ToS OCO sizing.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol, e.g. SPOT")
    parser.add_argument("--entry", type=float, default=None, help="Custom entry price")
    parser.add_argument("--stop", type=float, default=None, help="Custom stop price")
    parser.add_argument("--risk", type=float, default=None, help="Risk pct (e.g. 0.85)")
    parser.add_argument("--equity", type=float, default=None, help="Override account equity")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    args = parser.parse_args()

    res = analyze_ticker(args.symbol, entry=args.entry, stop=args.stop, risk_pct=args.risk, equity=args.equity)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    m, o = res["metrics"], res["tosOrder"]
    print(f"## {res['symbol']} ({res['moatTier']} · {res['sector']})")
    print(f"- 现价: ${m['close']:.2f} (1D {m['pct_1d']:+.2f}%, 5D {m['pct_5d']:+.2f}%) | ADR20: {m['adr20']}% | 乖离: {m['dist_ema20_atr']:+.1f}x ATR")
    print(f"- 周期: {res['priceCycle']} | 形态: {', '.join(m['tags']) or '无'}")
    print(f"- 65m: {res['intraday65m']}")
    print(f"- 财报: {res['nextEarnings']}")
    print(f"- ToS 主单: {o['primaryClipboard']}")
    if o.get("ocoStopLeg"):
        print(f"- ToS OCO: {o['ocoStopLeg']} | {o['ocoLockLeg']}")
    print(f"- Free-Roll: {o['freeRollNote']}")


if __name__ == "__main__":
    main()
