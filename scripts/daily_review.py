#!/usr/bin/env python3
"""Daily swing review CLI: generate draft, validate SSOT redlines, and finalize closing backtest."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from usstock.core.io import DAILY_DIR, read_json
from usstock.domain.backtest import run_backtest_eval
from usstock.domain.llm_review import generate_enriched_daily_review, get_last_llm_error
from usstock.domain.review import validate_review_dict


def main() -> None:
    parser = argparse.ArgumentParser(description="USStock daily review SSOT CLI.")
    parser.add_argument("json_path", nargs="?", help="Optional path to data/daily/YYYY-MM-DD.json to validate")
    parser.add_argument("--draft", action="store_true", help="Generate daily SSOT draft JSON")
    parser.add_argument("--finalize", action="store_true", help="Validate SSOT JSON and update backtest history")
    parser.add_argument("--no-cache", action="store_true", help="Force fresh market download")
    args = parser.parse_args()

    if args.draft:
        draft, llm_ok = generate_enriched_daily_review(use_cache=not args.no_cache, save=True)
        llm_txt = "on" if llm_ok else f"off: {get_last_llm_error() or 'unknown'}"
        print(f"[OK] Draft generated -> data/daily/{draft['date']}.json ({draft['regime']['label']}, llm={llm_txt})")
        return

    target = Path(args.json_path) if args.json_path else (sorted(DAILY_DIR.glob("*.json"))[-1] if DAILY_DIR.exists() and list(DAILY_DIR.glob("*.json")) else None)
    if target is None or not target.exists():
        print("[ERROR] No daily JSON found to validate.", file=sys.stderr)
        sys.exit(1)

    doc = read_json(target)
    errs = validate_review_dict(doc or {})
    if errs:
        print(f"[FAIL] {target.name} failed SSOT validation ({len(errs)} error(s)):", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    print(f"[OK] SSOT valid: {target.name} (date={doc['date']})")

    if args.finalize:
        bt = run_backtest_eval(use_cache=not args.no_cache)
        print(f"[OK] Backtest updated ({len(bt['records'])} records)")

    portal_url = (os.environ.get("USSTOCK_PORTAL_URL") or "http://127.0.0.1:8766").rstrip("/")
    print(f"[PORTAL] {portal_url}/daily?date={doc['date']}")


if __name__ == "__main__":
    main()
