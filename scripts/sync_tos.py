#!/usr/bin/env python3
"""Sync thinkorswim Account Statement CSV into data/positions.json."""

from __future__ import annotations

import argparse
from pathlib import Path

from usstock.domain.positions import load_positions_config, save_positions_config
from usstock.domain.tos import merge_tos_into_positions, parse_tos_statement_text


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync ToS Account Statement CSV into data/positions.json.")
    parser.add_argument("csv_path", help="Path to ToS exported CSV file")
    args = parser.parse_args()

    raw = Path(args.csv_path).read_text(encoding="utf-8-sig", errors="replace")
    parsed = parse_tos_statement_text(raw)
    merged, warnings = merge_tos_into_positions(load_positions_config(), parsed)
    save_positions_config(merged)
    print(f"[OK] Synced {len(merged['positions'])} position(s), equity=${merged['accountEquity']:,.2f}")
    for w in warnings:
        print(f"  [WARN] {w}")


if __name__ == "__main__":
    main()
