#!/usr/bin/env python3
"""Premarket fast briefing CLI: saves data/premarket/YYYY-MM-DD.json and optional Feishu alert."""

from __future__ import annotations

import argparse
import os

from usstock.core.notify import send_webhook
from usstock.domain.premarket import run_premarket_scan


def main() -> None:
    parser = argparse.ArgumentParser(description="USStock premarket scan & EP gap radar.")
    parser.add_argument("--no-save", action="store_true", help="Do not write data/premarket/YYYY-MM-DD.json")
    parser.add_argument("--notify", action="store_true", help="Send Feishu webhook when alerts are present")
    args = parser.parse_args()

    doc = run_premarket_scan(save=not args.no_save)
    print(f"[OK] Premarket scan {doc['date']} ({doc['generatedAt']}): {len(doc['positions'])} pos, {len(doc['epRadar'])} EP hits")
    for line in doc.get("alerts", []):
        print(f"  {line}")

    if args.notify and doc.get("alerts"):
        portal_url = (os.environ.get("USSTOCK_PORTAL_URL") or "https://23.94.70.80:8444").rstrip("/")
        body = "\n".join(doc["alerts"]) + f"\n查看详情：{portal_url}/premarket?date={doc['date']}"
        sent = send_webhook(f"USStock 盘前风控与 EP 雷达 ({doc['date']})", body)
        print(f"[NOTIFY] Feishu sent={sent}")


if __name__ == "__main__":
    main()
