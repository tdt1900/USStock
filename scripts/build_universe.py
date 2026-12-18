#!/usr/bin/env python3
"""Rebuild active Top-100 Core/Emerging Moat High-ADR (>=2.2%) universe."""

from __future__ import annotations

import argparse

from usstock.domain.universe import build_active_universe


def main() -> None:
    parser = argparse.ArgumentParser(description="Build active Top-100 US swing universe.")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh market download")
    parser.add_argument("--top", type=int, default=100, help="Max stocks to retain")
    args = parser.parse_args()

    res = build_active_universe(use_cache=not args.no_cache, top_n=args.top)
    print(f"[OK] Built active_top100.json: {res['count']} stocks (updated {res['updated_at']})")


if __name__ == "__main__":
    main()
