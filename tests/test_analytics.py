"""Tests for USStock Pro analytics engine: market clock, watchlist, charts, equity curve, heat simulator."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import pandas as pd
from fastapi.testclient import TestClient

from usstock.domain.analytics import (
    build_chart_payload,
    build_journal_analytics,
    get_market_status,
    simulate_position_impact,
    toggle_watchlist_symbol,
)
from usstock.market.calendar import NY_TZ
from usstock.portal import app as portal_app


def _sample_ohlcv(periods: int = 80, base: float = 100.0) -> pd.DataFrame:
    dates = pd.bdate_range("2026-08-01", periods=periods)
    closes = [base + i * 0.5 for i in range(periods)]
    return pd.DataFrame(
        {
            "Open": [c - 0.3 for c in closes],
            "High": [c + 1.2 for c in closes],
            "Low": [c - 1.1 for c in closes],
            "Close": closes,
            "Volume": [1_000_000 + i * 5000 for i in range(periods)],
        },
        index=dates,
    )


class TestAnalyticsPro(unittest.TestCase):
    def test_market_status_phases(self) -> None:
        st_pre = get_market_status(datetime(2026, 12, 18, 8, 30, tzinfo=NY_TZ))
        self.assertEqual(st_pre["phase"], "PRE")
        st_open = get_market_status(datetime(2026, 12, 18, 11, 15, tzinfo=NY_TZ))
        self.assertEqual(st_open["phase"], "OPEN")
        st_after = get_market_status(datetime(2026, 12, 18, 17, 10, tzinfo=NY_TZ))
        self.assertEqual(st_after["phase"], "AFTER")
        st_wknd = get_market_status(datetime(2026, 12, 19, 12, 0, tzinfo=NY_TZ))
        self.assertEqual(st_wknd["phase"], "CLOSED")
        self.assertFalse(st_wknd["isTradingDay"])

    def test_watchlist_toggle_persist(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wp = Path(td) / "watchlist.json"
            r1 = toggle_watchlist_symbol("nvda", note="leader", path=wp)
            self.assertTrue(r1["pinned"])
            self.assertEqual(r1["count"], 1)
            r2 = toggle_watchlist_symbol("NVDA", path=wp)
            self.assertFalse(r2["pinned"])
            self.assertEqual(r2["count"], 0)

    def test_chart_payload_and_held_overlays(self) -> None:
        ohlcv = {"SPY": _sample_ohlcv(80, 500.0), "NVDA": _sample_ohlcv(80, 100.0)}
        fake_pos = {
            "lockProfitR": 2.0,
            "positions": [{"symbol": "NVDA", "shares": 50, "entryPrice": 120.0, "stopPrice": 115.0, "initialStop": 115.0}],
        }
        with mock.patch("usstock.domain.analytics.load_positions_config", return_value=fake_pos):
            payload = build_chart_payload("NVDA", bars=60, ohlcv_override=ohlcv)
        self.assertEqual(payload["symbol"], "NVDA")
        self.assertEqual(payload["bars"], 60)
        self.assertTrue(all(k in payload["candles"][-1] for k in ("t", "o", "h", "l", "c", "v", "e10", "e20", "s50", "rs")))
        level_labels = [lv["label"] for lv in payload["levels"]]
        self.assertIn("持仓成本", level_labels)
        self.assertIn("当前止损", level_labels)

    def test_journal_analytics_equity_and_histogram(self) -> None:
        lots = [
            {
                "trade_id": "T1", "symbol": "NVDA", "entry_date": "2026-11-01", "exit_date": "2026-11-05",
                "shares": 100, "entry_price": 100.0, "initial_stop": 95.0, "exit_price": 112.0, "account_equity": 100000.0,
            },
            {
                "trade_id": "T2", "symbol": "AMD", "entry_date": "2026-11-06", "exit_date": "2026-11-08",
                "shares": 100, "entry_price": 100.0, "initial_stop": 95.0, "exit_price": 96.0, "account_equity": 100000.0,
            },
        ]
        res = build_journal_analytics(lots)
        self.assertEqual(len(res["equityCurve"]), 3)
        self.assertEqual(res["equityCurve"][-1]["equity"], 100800.0)
        self.assertEqual(res["streaks"]["maxWin"], 1)
        self.assertEqual(res["streaks"]["maxLoss"], 1)
        self.assertEqual(sum(b["count"] for b in res["rHistogram"]), 2)

    def test_pre_trade_heat_simulator_detects_theme_breach(self) -> None:
        fake_pos = {
            "accountEquity": 100000.0,
            "defaultRiskPct": 0.85,
            "maxOpenHeatPct": 3.0,
            "maxThemeHeatPct": 1.2,
            "maxSinglePosPct": 30.0,
            "lockProfitR": 2.0,
            "positions": [{"symbol": "NVDA", "shares": 100, "entryPrice": 100.0, "stopPrice": 93.0}],
        }
        with (
            mock.patch("usstock.domain.analytics.load_positions_config", return_value=fake_pos),
            mock.patch("usstock.domain.analytics.load_themes_config", return_value={"AI": ["NVDA", "AMD"]}),
        ):
            sim = simulate_position_impact("AMD", entry=100.0, stop=95.0, risk_pct=0.8)
        self.assertFalse(sim["heatBreached"])
        self.assertTrue(sim["themeBreached"])
        self.assertFalse(sim["allowed"])

    def test_pro_portal_endpoints_and_ui_shell(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wp = Path(td) / "watchlist.json"
            pfile = Path(td) / "positions.json"
            pfile.write_text(json.dumps({"accountEquity": 100000.0, "maxOpenHeatPct": 3.0, "positions": []}), encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.analytics.WATCHLIST_PATH", wp),
                mock.patch("usstock.domain.positions.POSITIONS_PATH", pfile),
                mock.patch("usstock.domain.analytics.load_positions_config", return_value={"accountEquity": 100000.0, "maxOpenHeatPct": 3.0, "positions": []}),
            ):
                client = TestClient(portal_app.create_app())
                self.assertEqual(client.get("/assets/charts.js").status_code, 200)
                self.assertIn("phase", client.get("/api/market-status").json())
                self.assertEqual(client.get("/api/universe/enriched").status_code, 200)
                self.assertEqual(client.get("/api/journal/analytics").status_code, 200)
                self.assertTrue(client.post("/api/watchlist/toggle", data={"symbol": "NVDA"}).json()["pinned"])
                self.assertEqual(client.get("/api/watchlist").json()["items"][0]["symbol"], "NVDA")
                sim_r = client.get("/api/positions/simulate?symbol=NVDA&entry=100&stop=95&risk=0.85")
                self.assertEqual(sim_r.status_code, 200)
                self.assertTrue(sim_r.json()["allowed"])
                home_html = client.get("/").text
                self.assertIn("cmdkMask", home_html)
                self.assertIn("mktPill", home_html)
                self.assertIn("/assets/charts.js", home_html)
                uni_html = client.get("/universe").text
                self.assertIn("RS Rating", uni_html)

    def test_flatten_ohlcv_columns_both_multiindex_orders_and_legacy_regime(self) -> None:
        from usstock.domain.deep_dive import analyze_ticker
        from usstock.market.quotes import flatten_ohlcv_columns

        idx = pd.bdate_range("2026-08-01", periods=70)
        vals = [[100.0, 102.0, 99.0, 101.0, 1_000_000]] * 70
        # Order A: (ticker, field) — returned by yfinance group_by="ticker" for single symbol
        df_a = pd.DataFrame(vals, index=idx, columns=pd.MultiIndex.from_product([["APP"], ["Open", "High", "Low", "Close", "Volume"]]))
        flat_a = flatten_ohlcv_columns(df_a)
        self.assertEqual(list(flat_a.columns), ["Open", "High", "Low", "Close", "Volume"])
        # Order B: (field, ticker)
        df_b = pd.DataFrame(vals, index=idx, columns=pd.MultiIndex.from_product([["Open", "High", "Low", "Close", "Volume"], ["APP"]]))
        flat_b = flatten_ohlcv_columns(df_b)
        self.assertEqual(list(flat_b.columns), ["Open", "High", "Low", "Close", "Volume"])

        # Legacy string-typed latest_regime.json must not crash analyze_ticker
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td)
            (cdir / "latest_regime.json").write_text(json.dumps({"regime": "RED (红灯 · 逆风防守)"}), encoding="utf-8")
            with (
                mock.patch("usstock.domain.deep_dive.CACHE_DIR", cdir),
                mock.patch("usstock.domain.deep_dive.fetch_ohlcv_batch", return_value={"SPY": _sample_ohlcv(70, 500.0), "APP": _sample_ohlcv(70, 100.0)}),
                mock.patch("usstock.domain.deep_dive.load_positions_config", return_value={"accountEquity": 100000.0, "positions": []}),
            ):
                out = analyze_ticker("APP", include_intraday=False)
            self.assertEqual(out["gateStatus"], "RED")


if __name__ == "__main__":
    unittest.main()
