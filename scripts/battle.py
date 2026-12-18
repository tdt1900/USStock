#!/usr/bin/env python3
"""Thin CLI entrypoint for Daily Live Battle Plan (<5 picks) & intraday state refresh."""

from __future__ import annotations

import argparse

from usstock.domain.battle import generate_battle_plan, refresh_battle_live


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate or refresh USStock daily battle plan (<5 picks).")
    parser.add_argument("--refresh", action="store_true", help="Refresh live quotes & trigger states for today's battle plan")
    parser.add_argument("--date", default=None, help="Target battle date YYYY-MM-DD (for --refresh)")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh OHLCV download")
    parser.add_argument("--no-earnings", action="store_true", help="Skip yfinance earnings check")
    args = parser.parse_args()

    if args.refresh:
        doc, alerts = refresh_battle_live(args.date, save=True)
        print(f"[OK] Refreshed battle {doc['date']} @ {doc.get('refreshedAt')} | picks={len(doc.get('picks', []))} | new_alerts={len(alerts)}")
        for a in alerts:
            print("  ", a)
        return

    doc = generate_battle_plan(use_cache=not args.no_cache, check_earnings=not args.no_earnings, save=True)
    print(f"[OK] Battle plan {doc['date']} ({doc['mode']}) | picks={len(doc['picks'])}/4 | slots={doc['budget']['maxSlots']}")
    for p in doc["picks"]:
        print(f"  [{p['slot']}] {p['symbol']:5s} trig=${p['entryTrigger']:.2f} cap=${p['limitCap']:.2f} stop=${p['stopPrice']:.2f} qty={p['plannedShares']}")


if __name__ == "__main__":
    main()
