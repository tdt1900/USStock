"""Integration tests for USStock v1.0 FastAPI Web Portal (auth, all pages, APIs, CSRF, CRUD, CSV import, settings)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from usstock.portal import app as portal_app
from usstock.portal import auth as portal_auth


class TestUSStockPortal(unittest.TestCase):
    def setUp(self) -> None:
        portal_auth.reset_rate_limits()
        self.app = portal_app.create_app()

    def test_healthz_always_open(self) -> None:
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": "secret-123"}, clear=False):
            resp = TestClient(self.app).get("/healthz")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["service"], "usstock-portal")

    def test_auth_redirects_and_cookie_login(self) -> None:
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": "topsecret"}, clear=False):
            client = TestClient(self.app)
            r = client.get("/daily", follow_redirects=False)
            self.assertEqual(r.status_code, 303)
            self.assertIn("/login", r.headers["location"])
            self.assertEqual(client.get("/api/daily").status_code, 401)
            self.assertEqual(client.post("/login", data={"token": "wrong", "next": "/daily"}, follow_redirects=False).status_code, 401)
            ok = client.post("/login", data={"token": "topsecret", "next": "/daily"}, follow_redirects=False)
            self.assertEqual(ok.status_code, 303)
            self.assertIn(portal_auth.SESSION_COOKIE, ok.cookies)
            self.assertEqual(client.get("/daily").status_code, 200)

    def test_all_pages_render_cleanly_even_with_empty_data(self) -> None:
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False):
            client = TestClient(self.app)
            for path, marker in [
                ("/", "USStock"),
                ("/daily", "USStock"),
                ("/positions", "Open Heat"),
                ("/premarket", "美股盘前极速预览"),
                ("/weekly", "美股周末深度复盘"),
                ("/universe", "护城河高弹性活跃 Top 100"),
                ("/backtest", "路径感知回测台账"),
                ("/journal", "实盘交易纪律账本"),
                ("/health", "作业健康与运行审计"),
                ("/settings", "密钥与飞书告警设置"),
            ]:
                resp = client.get(path)
                self.assertEqual(resp.status_code, 200, f"{path} failed")
                self.assertIn(marker, resp.text, f"{path} missing marker {marker}")

    def test_cross_origin_post_rejected(self) -> None:
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False):
            resp = TestClient(self.app).post(
                "/positions/delete",
                data={"symbol": "NVDA"},
                headers={"origin": "https://evil.example.com"},
            )
            self.assertEqual(resp.status_code, 403)

    def test_positions_crud_and_tos_csv_upload_isolated(self) -> None:
        sample_csv = (
            "Account Summary\nNet Liquidating Value,$125,000.00\n\n"
            "Equities\nSymbol,Description,Qty,Trade Price,Mark\n"
            "NVDA,NVIDIA,50,$120.00,$130.00\n\n"
            "Working Orders\nSymbol,Side,Order Type,Type,Price\n"
            "NVDA,SELL,STP,STOCK,$115.00\n"
        )
        with tempfile.TemporaryDirectory() as td:
            pos_file = Path(td) / "positions.json"
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.positions.POSITIONS_PATH", pos_file),
            ):
                client = TestClient(self.app)
                r_up = client.post(
                    "/positions/import-tos",
                    files={"file": ("statement.csv", sample_csv.encode("utf-8"), "text/csv")},
                    follow_redirects=False,
                )
                self.assertEqual(r_up.status_code, 303)
                data = client.get("/api/positions").json()
                self.assertEqual(data["accountEquity"], 125000.0)
                self.assertEqual(len(data["positions"]), 1)
                self.assertEqual(data["positions"][0]["stopPrice"], 115.0)

    def test_deep_dive_api_with_mock(self) -> None:
        fake = {
            "symbol": "SPOT", "sector": "Media", "moatTier": "CORE_MOAT", "themes": [],
            "priceCycle": "Stage 2", "intraday65m": "65m 多头", "nextEarnings": "2026-12-30",
            "metrics": {"close": 610.0, "pct_1d": 1.2, "pct_5d": 3.4, "adr20": 3.1, "dist_ema20_atr": 0.9, "rvol": 1.3, "rs_pct_20d": 5.0, "tags": ["RS蓝点"]},
            "heldPosition": None,
            "tosOrder": {"shares": 10, "entryTrigger": 611.0, "stopPrice": 590.0, "stopVsAdr": "1.1x ADR", "lockTargetPrice": 653.0, "positionPct": 6.1, "riskPct": 0.21, "primaryClipboard": "BUY +10 SPOT @615.00 STP 611.00 GTC", "ocoStopLeg": "SELL -10 SPOT @590.00 STP GTC", "ocoLockLeg": "SELL -5 SPOT @653.00 LMT GTC", "freeRollNote": "ok"},
            "accountEquity": 100000.0, "riskPct": 0.85,
        }
        with (
            mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
            mock.patch("usstock.portal.routes_api.analyze_ticker", return_value=fake),
        ):
            resp = TestClient(self.app).get("/api/deep-dive?symbol=SPOT")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["symbol"], "SPOT")

    def test_journal_crud_and_settings_copy_clean(self) -> None:
        csv_text = (
            "trade_id,symbol,entry_date,exit_date,shares,entry_price,initial_stop,exit_price\n"
            "T-99,PLTR,2026-12-01,2026-12-08,20,60,56,68\n"
        )
        with tempfile.TemporaryDirectory() as td:
            jp = Path(td) / "trades.json"
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.journal.JOURNAL_PATH", jp),
            ):
                client = TestClient(self.app)
                r_imp = client.post(
                    "/journal/import-csv",
                    files={"file": ("j.csv", csv_text.encode("utf-8"), "text/csv")},
                    follow_redirects=False,
                )
                self.assertEqual(r_imp.status_code, 303)
                page = client.get("/positions?tab=journal")
                self.assertEqual(page.status_code, 200)
                self.assertIn("T-99", page.text)
                r_del = client.post("/journal/delete", data={"trade_id": "T-99"}, follow_redirects=False)
                self.assertEqual(r_del.status_code, 303)
                self.assertNotIn("T-99", client.get("/positions?tab=journal").text)

                settings_html = client.get("/settings").text
                self.assertNotIn("<code>USSTOCK_WEBHOOK_URL</code>", settings_html)
                self.assertNotIn("secrets.json", settings_html)
                self.assertNotIn(".env", settings_html)

    def test_five_tab_navigation_and_subtabs(self) -> None:
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False):
            client = TestClient(self.app)
            home_html = client.get("/").text
            for nav_id in ("nav-home", "nav-review", "nav-desk", "nav-research", "nav-system"):
                self.assertIn(f'id="{nav_id}"', home_html)
            self.assertNotIn('id="nav-premarket"', home_html)
            self.assertNotIn('id="nav-backtest"', home_html)
            self.assertIn("持仓 Open Heat 阀门摘要", home_html)

            for path, active_nav, active_sub in [
                ("/daily", "nav-review", "subnav-daily"),
                ("/premarket", "nav-review", "subnav-premarket"),
                ("/weekly", "nav-review", "subnav-weekly"),
                ("/universe", "nav-research", "subnav-universe"),
                ("/backtest", "nav-research", "subnav-backtest"),
                ("/health", "nav-system", "subnav-health"),
                ("/settings", "nav-system", "subnav-settings"),
            ]:
                html = client.get(path).text
                self.assertIn(f'id="{active_nav}" class="active"', html, f"{path} top nav not active")
                self.assertIn(f'id="{active_sub}" class="tab-link active"', html, f"{path} subnav not active")

            pos_html = client.get("/positions").text
            self.assertIn('id="nav-desk" class="active"', pos_html)
            self.assertIn('id="foldAddPos"', pos_html)
            self.assertIn('id="foldRiskCfg"', pos_html)

    def test_lock_profit_r_and_home_focus_null_guard(self) -> None:
        fake_pos = {
            "accountEquity": 100000.0,
            "lockProfitR": 2.5,
            "positions": [{"symbol": "NVDA", "shares": 10, "entryPrice": 100.0, "stopPrice": 90.0}],
        }
        fake_doc = {
            "date": "2026-12-18",
            "regime": {"status": "GREEN", "label": "绿灯", "maxExposure": "80%", "vix": 15.0},
            "benchmarks": [],
            "mainlines": [],
            "focusList": [{"symbol": "NVDA", "participation": "跟踪", "setups": ["WedgePop"], "close": None, "stopPrice": None}],
            "nextDayPlan": {"openingOrder": ["NVDA"]},
            "conclusion": {"summary": "ok"},
        }
        with (
            mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
            mock.patch("usstock.portal.views.load_positions_config", return_value=fake_pos),
            mock.patch("usstock.portal.views.list_json_dates", return_value=["2026-12-18"]),
            mock.patch("usstock.portal.views.read_json", return_value=fake_doc),
        ):
            client = TestClient(self.app)
            pos_html = client.get("/positions").text
            self.assertEqual(client.get("/").status_code, 200)
            self.assertIn("+2.5R 目标", pos_html)
            self.assertIn("$125.00", pos_html)


if __name__ == "__main__":
    unittest.main()
