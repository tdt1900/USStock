"""Unit tests for core infrastructure (secrets_store, feishu_sign, SQLite job_runs, and job_runner guards)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from usstock.core import db, io as core_io, notify, secrets_store
from usstock.domain import journal, tos
from usstock.domain.review import validate_review_dict
from usstock.market import calendar as us_cal

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import job_runner  # noqa: E402


class TestCoreAndJobs(unittest.TestCase):
    def test_secrets_store_priority_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "secrets.json"
            with mock.patch.dict(os.environ, {"USSTOCK_WEBHOOK_URL": "https://env.example/hook"}, clear=False):
                self.assertEqual(secrets_store.get_secret("USSTOCK_WEBHOOK_URL", path=p), "https://env.example/hook")
                secrets_store.update_secrets({"USSTOCK_WEBHOOK_URL": "https://file.example/hook"}, path=p)
                self.assertEqual(secrets_store.get_secret("USSTOCK_WEBHOOK_URL", path=p), "https://file.example/hook")
                secrets_store.update_secrets({"USSTOCK_WEBHOOK_URL": "__CLEAR__"}, path=p)
                self.assertEqual(secrets_store.get_secret("USSTOCK_WEBHOOK_URL", path=p), "https://env.example/hook")

    def test_feishu_hmac_signature(self) -> None:
        ts, sign = notify.feishu_sign("my-secret", timestamp=1700000000)
        self.assertEqual(ts, "1700000000")
        self.assertTrue(len(sign) > 20)

    def test_sqlite_job_runs_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "usstock.db"
            rid = db.start_job_run("premarket", "2026-12-18", db_path=db_path)
            db.finish_job_run(rid, "success", duration_sec=1.5, summary="ok", db_path=db_path)
            self.assertTrue(db.has_successful_run("premarket", "2026-12-18", db_path=db_path))
            runs = db.recent_job_runs(limit=5, db_path=db_path)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["status"], "success")

    def test_job_runner_skips_non_trading_day(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "usstock.db"
            with mock.patch("job_runner.is_us_trading_day", return_value=False):
                res = job_runner.run_job("premarket", force=False, dry_run=True, db_path=db_path)
                self.assertIn("skipped", res)

    def test_archived_fixture_passes_ssot_validator(self) -> None:
        sample = json.loads((REPO_ROOT / "tests" / "fixtures" / "sample_daily.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_review_dict(sample), [])

    def test_list_json_dates_ignores_degraded_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "2026-12-18.json").write_text("{}", encoding="utf-8")
            (d / "2026-12-19.degraded.json").write_text("{}", encoding="utf-8")
            self.assertEqual(core_io.list_json_dates(d), ["2026-12-18"])

    def test_nyse_holidays_include_mlk_presidents_good_friday_memorial(self) -> None:
        for h in (date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25)):
            self.assertTrue(us_cal.is_us_market_holiday(h), f"Missing NYSE holiday {h}")
        self.assertFalse(us_cal.is_us_market_holiday(date(2026, 4, 6)))
        # NYSE stays open on Friday Dec 31 even when Jan 1 is Saturday (Rule 7.2)
        self.assertFalse(us_cal.is_us_market_holiday(date(2021, 12, 31)))
        self.assertFalse(us_cal.is_us_market_holiday(date(2027, 12, 31)))

    def test_journal_csv_without_direction_dedup_and_validation(self) -> None:
        csv_ok = (
            "trade_id,symbol,entry_date,exit_date,shares,entry_price,initial_stop,exit_price\n"
            "T-1,NVDA,2026-12-01,2026-12-10,12.5,120,115,130\n"
        )
        with tempfile.TemporaryDirectory() as td:
            jp = Path(td) / "trades.json"
            self.assertEqual(journal.import_journal_csv_text(csv_ok, path=jp), 1)
            self.assertEqual(journal.import_journal_csv_text(csv_ok, path=jp), 0)
            summary = journal.summarize_journal(journal.load_journal_lots(jp))
            self.assertEqual(summary["stats"]["total_trades"], 1)
            self.assertEqual(summary["trades"][0]["shares"], 12.5)
            with self.assertRaises(ValueError):
                journal.import_journal_csv_text("foo,bar\n1,2\n", path=jp)

    def test_journal_csv_filters_bad_rows_and_handles_mixed_empty_cells(self) -> None:
        csv_mix = (
            "trade_id,symbol,entry_date,exit_date,shares,entry_price,initial_stop,exit_price,setup_type,account_equity\n"
            "T-1,NVDA,2026-12-01,2026-12-10,10,100,95,110,WedgePop,100000\n"
            "T-2,AMD,2026-12-02,2026-12-11,10,150,140,160,,\n"
            "T-BAD,AAPL,bad-date,2026-12-10,,100,95,110,,\n"
        )
        with tempfile.TemporaryDirectory() as td:
            jp = Path(td) / "trades.json"
            self.assertEqual(journal.import_journal_csv_text(csv_mix, path=jp), 2)
            lots = journal.load_journal_lots(jp)
            self.assertEqual(len(lots), 2)
            summary = journal.summarize_journal(lots)
            setup_keys = {row["key"] for row in summary["by_setup"]}
            self.assertEqual(setup_keys, {"WedgePop", "未分类"})
            for tr in summary["trades"]:
                self.assertEqual(tr["account_equity"], 100000.0)

    def test_tos_parser_preserves_dot_tickers_and_fractional_shares(self) -> None:
        raw = "Equities\nSymbol,Qty,Trade Price,Mark\nBRK.B,2.5,$450.00,$460.00\n"
        parsed = tos.parse_tos_statement_text(raw)
        self.assertEqual(len(parsed["equities"]), 1)
        self.assertEqual(parsed["equities"][0]["symbol"], "BRK.B")
        self.assertEqual(parsed["equities"][0]["shares"], 2.5)


if __name__ == "__main__":
    unittest.main()
