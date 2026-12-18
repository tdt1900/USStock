#!/usr/bin/env python3
"""Weekly swing review CLI: saves data/weekly/YYYY-MM-DD.json."""

from __future__ import annotations

import argparse

from usstock.domain.weekly import run_weekly_scan


def main() -> None:
    parser = argparse.ArgumentParser(description="USStock weekly review & earnings calendar scan.")
    parser.add_argument("--with-earnings", action="store_true", help="Scan upcoming 10d earnings calendar")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh market download")
    parser.add_argument("--no-save", action="store_true", help="Do not write data/weekly/YYYY-MM-DD.json")
    args = parser.parse_args()

    doc = run_weekly_scan(with_earnings=args.with_earnings, use_cache=not args.no_cache, save=not args.no_save)
    print(f"[OK] Weekly scan {doc['date']}: {doc['summary']}")


if __name__ == "__main__":
    main()
