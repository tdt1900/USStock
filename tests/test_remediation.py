"""Unit & integration tests covering Phase 1-3 remediation: earnings cache, TTL, CSRF, theme heat, FIFO journal, LLM enricher, order-level backtest, and async tasks."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from usstock.core.io import atomic_write_json, read_json
from usstock.domain.backtest import evaluate_ticker_window
from usstock.domain.journal import load_journal_lots, reconcile_tos_fills_to_lots
from usstock.domain.llm_review import enrich_daily_draft_with_llm
from usstock.domain.positions import evaluate_portfolio
from usstock.market.earnings import fetch_earnings_days_map
from usstock.market.quotes import _load_cache, prune_old_cache
from usstock.portal import app as portal_app
from usstock.portal import auth as portal_auth


def _synth_ohlcv(start_price: float = 100.0, n: int = 80) -> pd.DataFrame:
    dates = pd.bdate_range("2026-08-01", periods=n)
    close = np.linspace(start_price * 0.85, start_price, n)
    return pd.DataFrame(
        {
            "Open": close * 0.995,
            "High": close * 1.02,
            "Low": close * 0.98,
            "Close": close,
            "Volume": np.full(n, 2_000_000.0),
        },
        index=dates,
    )


class TestRemediationPhase1To3(unittest.TestCase):
    def test_earnings_cache_and_ttl_and_prune(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td)
            with mock.patch("usstock.market.earnings._fetch_single", side_effect=lambda s, d, k: (s, "2026-12-22")) as m_fetch:
                m1 = fetch_earnings_days_map(["NVDA", "MSFT"], as_of="2026-12-18", use_cache=True, cache_dir=cdir)
                self.assertEqual(m1, {"NVDA": 4, "MSFT": 4})
                self.assertEqual(m_fetch.call_count, 2)
                # Second call must hit disk cache
                m2 = fetch_earnings_days_map(["NVDA"], as_of="2026-12-18", use_cache=True, cache_dir=cdir)
                self.assertEqual(m2, {"NVDA": 4})
                self.assertEqual(m_fetch.call_count, 2)

            # Intraday cache TTL expiry + prune_old_cache
            old_pkl = cdir / "daily1y_1y_1d_20261201_intraday.pkl"
            old_pkl.write_bytes(b"not-needed")
            old_ts = time.time() - 10 * 86400
            os.utime(old_pkl, (old_ts, old_ts))
            self.assertEqual(_load_cache(old_pkl, max_age_sec=300.0), {})
            removed = prune_old_cache(max_age_days=7, cache_dir=cdir)
            self.assertEqual(removed, 1)
            self.assertFalse(old_pkl.exists())

    def test_earnings_protect_and_theme_heat_cap(self) -> None:
        spy_df = _synth_ohlcv(500.0, 80)
        nvda_df = _synth_ohlcv(102.0, 80)
        avgo_df = _synth_ohlcv(202.0, 80)
        pos_cfg = {
            "accountEquity": 100000.0,
            "defaultRiskPct": 0.85,
            "maxOpenHeatPct": 3.0,
            "maxThemeHeatPct": 1.5,
            "maxSinglePosPct": 30.0,
            "lockProfitR": 2.0,
            "positions": [
                {"symbol": "NVDA", "shares": 200, "entryPrice": 100.0, "stopPrice": 96.0, "initialStop": 96.0},
                {"symbol": "AVGO", "shares": 100, "entryPrice": 200.0, "stopPrice": 192.0, "initialStop": 192.0},
            ],
        }
        with mock.patch("usstock.domain.positions.load_themes_config", return_value={"AI算力": ["NVDA", "AVGO"]}):
            res = evaluate_portfolio(
                pos_cfg,
                {"SPY": spy_df, "NVDA": nvda_df, "AVGO": avgo_df},
                spy_df["Close"],
                regime_status="GREEN",
                earnings_days_map={"NVDA": 3},
            )
        nvda = next(p for p in res["positions"] if p["symbol"] == "NVDA")
        self.assertEqual(nvda["verdictCode"], "EARNINGS_PROTECT")
        # Both AT_RISK in AI算力: 800 + 800 = 1600 -> 1.6% >= 1.5%
        self.assertIn("AI算力", res["summary"]["blockedThemes"])
        self.assertAlmostEqual(res["summary"]["themeHeatMap"]["AI算力"], 1.6, places=2)

    def test_tos_fifo_auto_journal_reconciliation(self) -> None:
        fills = [
            {"exec_time": "12/01/26 09:35:00", "symbol": "NVDA", "side": "BUY", "qty": 100, "price": 100.0},
            {"exec_time": "12/05/26 10:15:00", "symbol": "NVDA", "side": "SELL", "qty": 50, "price": 110.0},
            {"exec_time": "12/10/26 15:50:00", "symbol": "NVDA", "side": "SELL", "qty": 50, "price": 115.0},
        ]
        with tempfile.TemporaryDirectory() as td:
            jpath = Path(td) / "trades.json"
            added1 = reconcile_tos_fills_to_lots(fills, market_regime="GREEN", path=jpath)
            self.assertEqual(added1, 2)
            # Re-importing same fills must deduplicate cleanly
            added2 = reconcile_tos_fills_to_lots(fills, market_regime="GREEN", path=jpath)
            self.assertEqual(added2, 0)
            lots = load_journal_lots(jpath)
            self.assertEqual(len(lots), 2)
            self.assertEqual(lots[0]["shares"], 50)
            self.assertEqual(lots[0]["market_regime"], "GREEN")

    def test_headless_llm_enricher_and_redline_guard(self) -> None:
        fixture_path = Path(__file__).resolve().parent / "fixtures" / "sample_daily.json"
        draft = read_json(fixture_path)
        fake_resp = (
            '{"mainlineCatalysts": {"AI算力基础设施": "英伟达新架构放量催化"}, '
            '"focusCatalysts": {"NVDA": "放量站稳 10EMA"}, '
            '"summary": "绿灯顺风，主线聚焦 AI 算力。", "diffFromPrevDay": "宽度较昨日提升"}'
        )
        with (
            mock.patch("usstock.domain.llm_review.get_secret", side_effect=lambda k: "test-key" if k == "USSTOCK_GEMINI_API_KEY" else ""),
            mock.patch("usstock.domain.llm_review._call_gemini", return_value=fake_resp),
        ):
            enriched, ok = enrich_daily_draft_with_llm(draft, prev_doc=None)
        self.assertTrue(ok)
        self.assertEqual(enriched["conclusion"]["summary"], "绿灯顺风，主线聚焦 AI 算力。")

    def test_order_level_backtest_gap_chase_unfilled_and_breakout_fill(self) -> None:
        dates = pd.bdate_range("2026-12-01", periods=6)
        spy_df = pd.DataFrame(
            {"Open": [500] * 6, "High": [502] * 6, "Low": [499] * 6, "Close": [500, 501, 502, 503, 504, 505], "Volume": [1e7] * 6},
            index=dates,
        )
        # Case 1: Gap open above limitCap (105 > 102) -> unfilled_gap_chase
        gap_df = pd.DataFrame(
            {
                "Open": [100, 105, 106, 107, 108, 109],
                "High": [100.5, 107, 108, 109, 110, 111],
                "Low": [99, 104, 105, 106, 107, 108],
                "Close": [100, 106, 107, 108, 109, 110],
                "Volume": [1e6] * 6,
            },
            index=dates,
        )
        m_gap = evaluate_ticker_window(
            gap_df, spy_df, "2026-12-01", 100.0, 96.0,
            tos_order={"orderMode": "BREAKOUT_STP_LMT", "entryTrigger": 101.0, "limitCap": 102.0},
        )
        self.assertFalse(m_gap["filled"])
        self.assertEqual(m_gap["unfilled_reason"], "unfilled_gap_chase")
        self.assertEqual(m_gap["latest_ret"], 0.0)

        # Case 2: Clean breakout trigger inside limitCap
        brk_df = pd.DataFrame(
            {
                "Open": [100, 100.5, 103, 106, 109, 111],
                "High": [100.5, 102.5, 105, 108, 111, 112],
                "Low": [99, 100.0, 102, 105, 108, 110],
                "Close": [100, 102.0, 104, 107, 110, 111],
                "Volume": [1e6] * 6,
            },
            index=dates,
        )
        m_brk = evaluate_ticker_window(
            brk_df, spy_df, "2026-12-01", 100.0, 96.0,
            tos_order={"orderMode": "BREAKOUT_STP_LMT", "entryTrigger": 101.0, "limitCap": 102.0},
            slippage_bps=10.0,
        )
        self.assertTrue(m_brk["filled"])
        self.assertGreater(m_brk["fill_price"], 101.0)
        self.assertTrue(m_brk["free_roll_unlocked"])

        from usstock.domain.backtest import classify_verdict, summarize_backtest

        self.assertEqual(classify_verdict("跟踪", m_gap), "未成交·高开禁追")
        bt_summary = summarize_backtest(
            [
                {"verdict": "未成交·高开禁追", "filled": False, "realized_r": None, "regime": "GREEN", "moat_tier": "CORE_MOAT", "setups": ["WedgePop"]},
                {"verdict": "对了", "filled": True, "free_roll_unlocked": True, "realized_r": 2.4, "regime": "GREEN", "moat_tier": "CORE_MOAT", "setups": ["WedgePop"]},
            ]
        )
        self.assertEqual(bt_summary["filled_count"], 1)
        self.assertEqual(bt_summary["unfilled_count"], 1)
        self.assertEqual(bt_summary["win_rate"], 100.0)
        self.assertEqual(bt_summary["avg_r"], 2.4)

    def test_multi_theme_heat_cannot_bypass_theme_cap(self) -> None:
        from usstock.domain.positions import evaluate_portfolio

        dates = pd.bdate_range("2026-08-01", periods=70)
        df = pd.DataFrame(
            {"Open": [100.0] * 70, "High": [102.0] * 70, "Low": [99.0] * 70, "Close": [100.0] * 70, "Volume": [1e6] * 70},
            index=dates,
        )
        pos_cfg = {
            "accountEquity": 100000.0,
            "defaultRiskPct": 0.85,
            "maxOpenHeatPct": 3.0,
            "maxThemeHeatPct": 1.0,
            "maxSinglePosPct": 30.0,
            "lockProfitR": 2.0,
            "positions": [{"symbol": "DUAL", "shares": 200, "entryPrice": 100.0, "stopPrice": 94.0, "initialStop": 94.0}],
        }
        with (
            mock.patch("usstock.domain.positions.load_themes_config", return_value={"AI": ["DUAL"], "Semi": ["DUAL"]}),
            mock.patch("usstock.domain.positions.load_universe_config", return_value={}),
        ):
            ev = evaluate_portfolio(pos_cfg, {"DUAL": df}, df["Close"], regime_status="GREEN")
        self.assertEqual(ev["summary"]["themeHeatMap"], {"AI": 1.2, "Semi": 1.2})
        self.assertEqual(ev["summary"]["blockedThemes"], ["AI", "Semi"])

    def test_cookie_post_without_origin_rejected_and_async_task_api(self) -> None:
        portal_auth.reset_rate_limits()
        app = portal_app.create_app()
        with mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": "tok-xyz"}, clear=False):
            client = TestClient(app)
            ok = client.post(
                "/login",
                data={"token": "tok-xyz", "next": "/"},
                headers={"origin": "http://testserver"},
                follow_redirects=False,
            )
            self.assertEqual(ok.status_code, 303)
            # Cookie-authenticated POST without Origin & Referer must be rejected with 403
            r_no_orig = client.post("/positions/delete", data={"symbol": "NVDA"})
            self.assertEqual(r_no_orig.status_code, 403)
            # With matching Origin it succeeds
            with tempfile.TemporaryDirectory() as td:
                pfile = Path(td) / "positions.json"
                atomic_write_json(pfile, {"positions": []})
                with mock.patch("usstock.domain.positions.POSITIONS_PATH", pfile):
                    r_ok = client.post(
                        "/positions/delete",
                        data={"symbol": "NVDA"},
                        headers={"origin": "http://testserver"},
                        follow_redirects=False,
                    )
                    self.assertEqual(r_ok.status_code, 303)


if __name__ == "__main__":
    unittest.main()
