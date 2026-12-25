"""Integration tests for USStock v1.0 FastAPI Web Portal (auth, all pages, APIs, CSRF, CRUD, CSV import, settings)."""

from __future__ import annotations

import json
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
            payload = resp.json()
            self.assertEqual(payload["symbol"], "SPOT")
            self.assertIsInstance(payload.get("pinned"), bool)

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

    def test_position_stop_breakeven_scale_out_and_theme_heat_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "positions.json"
            jfile = Path(td) / "trades.json"
            pfile.write_text(
                json.dumps(
                    {
                        "updatedAt": "2026-12-18",
                        "accountEquity": 100000.0,
                        "defaultRiskPct": 0.85,
                        "maxOpenHeatPct": 3.0,
                        "maxThemeHeatPct": 1.5,
                        "maxSinglePosPct": 30.0,
                        "lockProfitR": 2.0,
                        "positions": [
                            {"symbol": "NVDA", "shares": 100, "entryPrice": 100.0, "stopPrice": 95.0, "initialStop": 95.0, "entryDate": "2026-12-10"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.positions.POSITIONS_PATH", pfile),
                mock.patch("usstock.domain.journal.JOURNAL_PATH", jfile),
            ):
                client = TestClient(self.app)
                r_cfg = client.post(
                    "/positions/config",
                    data={
                        "accountEquity": "120000",
                        "defaultRiskPct": "0.8",
                        "maxOpenHeatPct": "3.0",
                        "maxThemeHeatPct": "1.2",
                        "maxSinglePosPct": "25",
                        "lockProfitR": "2.2",
                    },
                    follow_redirects=False,
                )
                self.assertEqual(r_cfg.status_code, 303)
                self.assertEqual(json.loads(pfile.read_text(encoding="utf-8"))["maxThemeHeatPct"], 1.2)

                # One-click Free-Roll breakeven
                r_be = client.post("/positions/stop", data={"symbol": "NVDA", "mode": "breakeven"}, follow_redirects=False)
                self.assertEqual(r_be.status_code, 303)
                pos_after_be = json.loads(pfile.read_text(encoding="utf-8"))["positions"][0]
                self.assertEqual(pos_after_be["stopPrice"], 100.0)

                # Scale out half -> updates shares & writes journal lot
                r_so = client.post(
                    "/positions/scale-out",
                    data={"symbol": "NVDA", "sell_shares": "50", "exit_price": "112.0", "move_to_be": "1"},
                    follow_redirects=False,
                )
                self.assertEqual(r_so.status_code, 303)
                pos_after_so = json.loads(pfile.read_text(encoding="utf-8"))["positions"][0]
                self.assertEqual(pos_after_so["shares"], 50)
                lots = json.loads(jfile.read_text(encoding="utf-8"))["lots"]
                self.assertEqual(len(lots), 1)
                self.assertEqual(lots[0]["exit_price"], 112.0)

                # Reject invalid exit_date < entry_date in journal_add
                r_bad_j = client.post(
                    "/journal/add",
                    data={
                        "trade_id": "BAD-DATE",
                        "symbol": "NVDA",
                        "entry_date": "2026-12-15",
                        "exit_date": "2026-12-10",
                        "shares": "10",
                        "entry_price": "100",
                        "initial_stop": "95",
                        "exit_price": "105",
                    },
                    follow_redirects=False,
                )
                self.assertEqual(r_bad_j.status_code, 303)
                self.assertEqual(len(json.loads(jfile.read_text(encoding="utf-8"))["lots"]), 1)

                # Backtest & home cockpit smoke checks
                self.assertIn("今日作战台", client.get("/").text)
                self.assertIn("已成交 / 成交率", client.get("/backtest").text)

    def test_api_daily_generate_reports_llm_status_and_error(self) -> None:
        fake_doc = {"date": "2026-12-23", "regime": {"status": "GREEN"}}
        with (
            mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
            mock.patch("usstock.portal.routes_analytics.generate_enriched_daily_review", return_value=(fake_doc, False)),
            mock.patch("usstock.portal.routes_analytics.get_last_llm_error", return_value="HTTP 429: Quota exceeded"),
            mock.patch("usstock.portal.routes_analytics.run_backtest_eval", return_value={"records": []}),
        ):
            client = TestClient(self.app)
            resp = client.post("/api/daily/generate")
            self.assertEqual(resp.status_code, 202)
            tid = resp.json()["taskId"]
            import time

            status_payload: dict[str, object] = {}
            for _ in range(30):
                status_payload = client.get(f"/api/tasks/{tid}").json()
                if status_payload.get("status") != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(status_payload.get("status"), "done")
            res = status_payload.get("result")
            self.assertIsInstance(res, dict)
            self.assertFalse(res["llm"])  # type: ignore[index]
            self.assertEqual(res["llmError"], "HTTP 429: Quota exceeded")  # type: ignore[index]

    def test_ui_design_tokens_and_guardrails(self) -> None:
        import re

        from usstock.portal import styles, ui_tokens

        self.assertEqual(ui_tokens.DARK_TOKENS["bg-page"], "#07080A")
        self.assertEqual(ui_tokens.DARK_TOKENS["bg-panel"], "#111216")
        self.assertEqual(ui_tokens.DARK_TOKENS["up"], "#00B574")
        self.assertEqual(ui_tokens.DARK_TOKENS["down"], "#F6465D")
        self.assertEqual(ui_tokens.DARK_TOKENS["cta-bg"], "#F5F6F8")
        self.assertNotIn("backdrop-filter", styles.TERMINAL_CSS)
        self.assertIsNone(re.search(r"thead\s+th\s*\{[^}]*position\s*:\s*sticky", styles.TERMINAL_CSS))
        self.assertIn(".callout-info { border-left-color:", styles.TERMINAL_CSS)
        self.assertIn("inset: -6px 0;", styles.TERMINAL_CSS)
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False):
            client = TestClient(self.app)
            html = client.get("/").text
            self.assertIn("mob-nav", html)
            self.assertIn("homeChartBox", html)
            self.assertNotIn("renderLoadingSkeleton(el, 360)", html)
            self.assertNotRegex(html, r"<[^>]+\bautofocus\b")
            self.assertIn("blurInitialInput", html)
            self.assertIn("lockNavSearch", html)
            self.assertIn("onfocus=\"if(window.__usstockNavGesture)this.removeAttribute('readonly')\"", html)
            self.assertNotIn('<form class="nav-search"', html)
            self.assertIn('id="navSymInput" type="search"', html)
            self.assertIn("readonly", html)
            self.assertIn("&#39;", html)
            self.assertIn("renderDrawerError", html)
            self.assertNotIn("onclick=\"openStockDrawer('", html)
            self.assertIn('id="drStarBtn"', html)
            charts_js = client.get("/assets/charts.js").text
            self.assertIn("disconnectObserver", charts_js)
            self.assertIn("observeResize(container, function(){ renderEquityCurve", charts_js)
            self.assertIn("observeResize(container, function(){ renderRHistogram", charts_js)
            self.assertIn("T.upBg", charts_js)
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": "secret-token"}, clear=False):
            login_html = TestClient(self.app).get("/login").text
            self.assertIn("background: var(--cta-bg)", login_html)
            self.assertNotRegex(login_html, r"<[^>]+\bautofocus\b")


if __name__ == "__main__":
    unittest.main()
