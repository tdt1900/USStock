"""Unit tests for core infrastructure (secrets_store, feishu_sign, SQLite job_runs, and job_runner guards)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from usstock.core import db, notify, secrets_store
from usstock.domain.review import validate_review_dict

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


if __name__ == "__main__":
    unittest.main()
