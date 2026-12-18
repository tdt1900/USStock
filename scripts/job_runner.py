#!/usr/bin/env python3
"""Unified serial VPS job runner (flock + US trading-day guard + SQLite job_runs audit + Feishu alert)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from usstock.core.db import finish_job_run, has_successful_run, recent_job_runs, start_job_run
from usstock.core.io import DATA_DIR, file_lock
from usstock.core.notify import send_webhook
from usstock.domain.backtest import run_backtest_eval
from usstock.domain.premarket import run_premarket_scan
from usstock.domain.universe import build_active_universe
from usstock.domain.weekly import run_weekly_scan
from usstock.market.calendar import NY_TZ, is_us_trading_day

LOCK_PATH = DATA_DIR / ".job_runner.lock"
VALID_JOBS = ("premarket", "postclose", "weekly")


def run_job(job: str, *, force: bool = False, dry_run: bool = False, db_path: Path | None = None) -> str:
    now_ny = datetime.now(NY_TZ)
    trade_date = now_ny.strftime("%Y-%m-%d")

    if job in ("premarket", "postclose") and not force and not is_us_trading_day(now_ny.date()):
        return f"skipped (non-trading day {trade_date})"
    if not force and has_successful_run(job, trade_date, db_path=db_path):
        return f"skipped (already succeeded for {trade_date})"
    if dry_run:
        return f"dry-run ok ({job} @ {trade_date})"

    portal_url = (os.environ.get("USSTOCK_PORTAL_URL") or "https://23.94.70.80:8444").rstrip("/")
    t0 = time.monotonic()
    run_id = start_job_run(job, trade_date, db_path=db_path)
    try:
        if job == "premarket":
            doc = run_premarket_scan(save=True)
            alerts = doc.get("alerts", [])
            summary = f"pos={len(doc['positions'])}, ep={len(doc['epRadar'])}, alerts={len(alerts)}"
            if alerts:
                send_webhook(
                    f"USStock 盘前风控与 EP 雷达 ({doc['date']})",
                    "\n".join(alerts) + f"\n详情：{portal_url}/premarket?date={doc['date']}",
                )
        elif job == "postclose":
            bt = run_backtest_eval(use_cache=False)
            summary = f"backtest records={len(bt['records'])}"
        elif job == "weekly":
            uni = build_active_universe(use_cache=False)
            wk = run_weekly_scan(with_earnings=True, use_cache=True, save=True)
            summary = f"universe={uni['count']}, weekly={wk['date']}"
        else:
            raise ValueError(f"Unknown job: {job}")

        finish_job_run(run_id, "success", duration_sec=time.monotonic() - t0, summary=summary, db_path=db_path)
        return f"success ({summary})"
    except Exception as exc:
        finish_job_run(run_id, "failed", duration_sec=time.monotonic() - t0, error=str(exc), db_path=db_path)
        send_webhook(f"⚠️ USStock 定时作业失败: {job}", f"交易日: {trade_date}\n错误: {exc}\n查看：{portal_url}/health")
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="USStock unified serial job runner.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="Run a scheduled job")
    p_run.add_argument("job", choices=VALID_JOBS)
    p_run.add_argument("--force", action="store_true", help="Ignore trading-day and idempotency guards")
    p_run.add_argument("--dry-run", action="store_true", help="Check guards without executing")

    sub.add_parser("status", help="Show recent job runs")
    args = parser.parse_args()

    if args.cmd == "status":
        for r in recent_job_runs(limit=15):
            print(f"#{r['id']} {r['job']:10s} {r['trade_date']} {r['status']:8s} {r['duration_sec'] or 0:.1f}s {r['summary'] or r['error'] or ''}")
        return

    with file_lock(LOCK_PATH):
        try:
            res = run_job(args.job, force=args.force, dry_run=args.dry_run)
            print(f"[OK] {args.job}: {res}")
        except Exception as exc:
            print(f"[FAIL] {args.job}: {exc}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
