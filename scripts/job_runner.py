#!/usr/bin/env python3
"""Unified serial VPS job runner (flock + US trading-day guard + SQLite job_runs audit + Feishu alert)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime, time as dt_time
from pathlib import Path

from usstock.core.db import finish_job_run, has_successful_run, recent_job_runs, start_job_run
from usstock.core.io import DAILY_DIR, DATA_DIR, atomic_write_json, file_lock, list_json_dates, read_json
from usstock.core.notify import send_webhook
from usstock.domain.backtest import run_backtest_eval
from usstock.domain.battle import generate_battle_plan, refresh_battle_live
from usstock.domain.llm_review import enrich_daily_draft_with_llm
from usstock.domain.premarket import run_premarket_scan
from usstock.domain.regime import build_daily_draft
from usstock.domain.tos import export_tos_watchlist
from usstock.domain.universe import build_active_universe
from usstock.domain.weekly import run_weekly_scan
from usstock.market.calendar import NY_TZ, is_us_trading_day
from usstock.market.quotes import prune_old_cache

LOCK_PATH = DATA_DIR / ".job_runner.lock"
VALID_JOBS = ("premarket", "intraday", "postclose", "weekly")


def run_job(job: str, *, force: bool = False, dry_run: bool = False, db_path: Path | None = None) -> str:
    now_ny = datetime.now(NY_TZ)
    trade_date = now_ny.strftime("%Y-%m-%d")

    if job in ("premarket", "intraday", "postclose") and not force and not is_us_trading_day(now_ny.date()):
        return f"skipped (non-trading day {trade_date})"
    if job == "intraday" and not force and not (dt_time(9, 25) <= now_ny.time() <= dt_time(16, 5)):
        return f"skipped (outside regular US hours {now_ny.strftime('%H:%M ET')})"
    if job != "intraday" and not force and has_successful_run(job, trade_date, db_path=db_path):
        return f"skipped (already succeeded for {trade_date})"
    if dry_run:
        return f"dry-run ok ({job} @ {trade_date})"

    portal_url = (os.environ.get("USSTOCK_PORTAL_URL") or "http://127.0.0.1:8766").rstrip("/")
    t0 = time.monotonic()
    run_id = start_job_run(job, trade_date, db_path=db_path)
    try:
        if job == "premarket":
            doc = run_premarket_scan(save=True)
            battle_doc = generate_battle_plan(use_cache=True, check_earnings=True, save=True)
            alerts = list(doc.get("alerts", []))
            battle_syms = [f"{p['slot']}:{p['symbol']}(@${p['entryTrigger']:.2f})" for p in battle_doc.get("picks", [])]
            if battle_syms:
                alerts.append("🎯 今日作战单 (<5只): " + ", ".join(battle_syms))
            summary = f"pos={len(doc['positions'])}, ep={len(doc['epRadar'])}, battle={len(battle_syms)}, alerts={len(alerts)}"
            if alerts:
                send_webhook(
                    f"USStock 盘前风控与今日作战单 ({doc['date']})",
                    "\n".join(alerts) + f"\n作战台：{portal_url}/battle?date={battle_doc['date']}\n盘前详情：{portal_url}/premarket?date={doc['date']}",
                )
        elif job == "intraday":
            bdoc, new_alerts = refresh_battle_live(trade_date, save=True)
            summary = f"picks={len(bdoc.get('picks', []))}, new_alerts={len(new_alerts)}"
            if new_alerts:
                send_webhook(
                    f"⚡ USStock 盘中实盘触发告警 ({bdoc['date']})",
                    "\n".join(new_alerts) + f"\n立即处理：{portal_url}/battle?date={bdoc['date']}",
                )
        elif job == "postclose":
            prev_dates = list_json_dates(DAILY_DIR)
            prev_doc = read_json(DAILY_DIR / f"{prev_dates[0]}.json") if prev_dates else None
            draft = build_daily_draft(use_cache=False, save=False)
            final_doc, llm_ok = enrich_daily_draft_with_llm(draft, prev_doc)
            as_of = str(final_doc["date"])
            atomic_write_json(DAILY_DIR / f"{as_of}.json", final_doc)
            export_tos_watchlist(
                [p["symbol"] for p in final_doc.get("positionActions", [])],
                [f["symbol"] for f in final_doc.get("focusList", [])],
            )
            bt = run_backtest_eval(use_cache=True)
            pruned = prune_old_cache(max_age_days=7)
            summary = f"daily={as_of}, llm={'on' if llm_ok else 'off'}, bt={len(bt['records'])}, pruned={pruned}"
            reg_lbl = (final_doc.get("regime") or {}).get("label", "")
            conc = (final_doc.get("conclusion") or {}).get("summary", "")
            send_webhook(
                f"USStock 盘后复盘已归档 ({as_of})",
                f"大盘: {reg_lbl}\n结论: {conc}\n查看：{portal_url}/daily?date={as_of}",
            )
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
