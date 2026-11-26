"""Comprehensive offline unit tests for USStock v1.1: SSOT gates, Free-Roll state machine, ToS sync/orders, premarket baseline, and path backtest."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SWING_SCRIPTS = PROJECT_ROOT / ".agents" / "skills" / "us-swing-review" / "scripts"
PREMARKET_SCRIPTS = PROJECT_ROOT / ".agents" / "skills" / "us-premarket-preview" / "scripts"
sys.path.insert(0, str(SWING_SCRIPTS))
sys.path.insert(0, str(PREMARKET_SCRIPTS))

from common import compute_theme_resonance, detect_setups, get_us_session_cache_key  # noqa: E402
from eval_swing import classify_verdict, evaluate_ticker_window  # noqa: E402
from journal_review import aggregate_lots_by_trade  # noqa: E402
from position_manager import evaluate_portfolio  # noqa: E402
from premarket_scan import extract_regular_vs_ext_move  # noqa: E402
from sync_tos_csv import merge_tos_into_positions, parse_tos_statement_text  # noqa: E402
from tos_helper import build_tos_order_plan  # noqa: E402
from validate_review import validate_review_dict  # noqa: E402


class TestUSSwingSystem(unittest.TestCase):
    def _sample_daily(
        self,
        regime_status: str = "GREEN",
        participation: str = "跟踪",
        open_heat: float = 0.85,
        adr_pct: float = 3.5,
        stop_price: float = 96.5,
        dist_atr: float = 1.0,
        entry_plan: str = "突破买入",
    ) -> dict:
        return {
            "schemaVersion": "1.1",
            "date": "2026-11-25",
            "mode": "closing",
            "subtitle": "美股护城河核心池收盘定版",
            "portfolioSummary": {
                "accountEquity": 100000.0,
                "openHeatPct": open_heat,
                "maxOpenHeatPct": 3.0,
                "remainingHeatPct": max(0.0, 3.0 - open_heat),
                "totalExposurePct": 25.0,
                "positionCount": 1,
                "riskFreeCount": 0,
                "atRiskCount": 1,
                "canOpenNew": (regime_status != "RED") and (open_heat < 3.0),
                "gateNote": "ok",
            },
            "positionActions": [],
            "regime": {
                "status": regime_status,
                "label": regime_status,
                "maxExposure": "60%~100%",
                "vix": 15.0,
                "tnx": 4.2,
                "breadthAbove20Pct": 65.0,
                "breadthAbove50Pct": 60.0,
                "ratio5d3Pct": 1.5,
                "ratio10d3Pct": 1.4,
                "up3Count": 12,
                "dn3Count": 3,
            },
            "benchmarks": [],
            "sectorEtfs": [],
            "marketFeatures": [{"label": "test", "body": "ok"}],
            "mainlines": [
                {
                    "theme": "流媒体与数字广告平台",
                    "tier": "T1",
                    "stage": "发酵",
                    "prevStatus": "—",
                    "currStatus": "延续",
                    "resonanceStatus": "🔥强共振主线",
                    "upTodayRatio": "3/4 (75%)",
                    "above20Pct": 75.0,
                    "avg5dPct": 3.0,
                    "avg20dPct": 8.0,
                    "leaders": ["SPOT"],
                    "catalyst": "beat",
                    "participation": participation,
                    "keyValidation": "守住20EMA",
                    "falsification": "放量跌破20EMA",
                }
            ],
            "fadingThemes": [],
            "focusList": [
                {
                    "symbol": "SPOT",
                    "moatTier": "CORE_MOAT",
                    "themes": ["流媒体与数字广告平台"],
                    "themeResonance": "🔥主线共振",
                    "close": 100.0,
                    "pct1d": 2.0,
                    "pct5d": 5.0,
                    "adr20Pct": adr_pct,
                    "rvol": 1.5,
                    "dist20emaAtr": dist_atr,
                    "setups": ["RS蓝点", "WedgePop"],
                    "participation": participation,
                    "entryPlan": entry_plan,
                    "stopPrice": stop_price,
                    "stopVsAdr": "1.0x ADR",
                    "catalyst": "财报超预期",
                }
            ],
            "avoidWarnings": [],
            "highRvolWatch": [],
            "nextDayPlan": {"openingOrder": [], "exposureNote": "", "keyTriggers": []},
            "conclusion": {"summary": "ok", "diffFromPrevDay": "none"},
        }

    def test_red_regime_and_open_heat_lock_forbid_tracking(self) -> None:
        doc_red = self._sample_daily(regime_status="RED", participation="跟踪")
        errs_red = validate_review_dict(doc_red)
        self.assertTrue(any("RED" in e for e in errs_red))

        doc_heat = self._sample_daily(regime_status="GREEN", participation="跟踪", open_heat=3.05)
        errs_heat = validate_review_dict(doc_heat)
        self.assertTrue(any("Open Portfolio Heat" in e for e in errs_heat))

    def test_numeric_adr_stop_and_anti_chase_redlines(self) -> None:
        # Below 2.2% ADR rejected
        doc_low_adr = self._sample_daily(adr_pct=1.8, stop_price=98.5)
        self.assertTrue(any("2.2%" in e for e in validate_review_dict(doc_low_adr)))

        # Stop wider than 1.25x ADR rejected for '跟踪'
        doc_wide_stop = self._sample_daily(adr_pct=3.0, stop_price=95.0)  # 5% > 1.25 * 3%
        self.assertTrue(any("1.25x ADR" in e for e in validate_review_dict(doc_wide_stop)))

        # Extended > 2.0x ATR without pullback note rejected
        doc_chase = self._sample_daily(dist_atr=2.3, entry_plan="现价追涨突破")
        self.assertTrue(any(">2.0x ATR" in e for e in validate_review_dict(doc_chase)))

    def test_small_sample_guard_in_theme_resonance(self) -> None:
        base_item = {"pct_1d": 2.5, "pct_5d": 3.0, "pct_20d": 10.0, "rvol": 1.5, "above_20ema": True, "rs_pct_20d": 12.0}
        two_stocks = {s: {"symbol": s, **base_item} for s in ("DIS", "SPOT")}
        rows_small = compute_theme_resonance(two_stocks, {"流媒体": ["DIS", "SPOT"]}, min_core_count=4)
        self.assertEqual(rows_small[0]["status"], "⚡局部活跃(小样本)")

        four_stocks = {s: {"symbol": s, **base_item} for s in ("DIS", "SPOT", "NFLX", "META")}
        rows_full = compute_theme_resonance(four_stocks, {"流媒体": ["DIS", "SPOT", "NFLX", "META"]}, min_core_count=4)
        self.assertEqual(rows_full[0]["status"], "🔥强共振主线")

    def test_session_cache_key_distinguishes_intraday_and_thanksgiving(self) -> None:
        ny = ZoneInfo("America/New_York")
        intraday_wed = datetime(2026, 11, 25, 11, 0, tzinfo=ny)
        self.assertEqual(get_us_session_cache_key(intraday_wed), ("20261125", "intraday"))
        thanksgiving_thu = datetime(2026, 11, 26, 11, 0, tzinfo=ny)
        self.assertEqual(get_us_session_cache_key(thanksgiving_thu), ("20261125", "closed"))

    def test_premarket_uses_1600_regular_close_not_afterhours(self) -> None:
        ny = ZoneInfo("America/New_York")
        idx = pd.to_datetime(
            [
                "2026-11-24 15:45:00",  # Regular close = 100.0
                "2026-11-24 17:00:00",  # After-hours jump = 110.0
                "2026-11-25 08:30:00",  # Premarket = 110.0
            ]
        ).tz_localize(ny)
        df = pd.DataFrame({"Close": [100.0, 110.0, 110.0], "Volume": [50000, 12000, 8000]}, index=idx)
        res = extract_regular_vs_ext_move(df, is_equity=True)
        self.assertIsNotNone(res)
        self.assertEqual(res["ref_close"], 100.0)
        self.assertEqual(res["chg_pct"], 10.0)
        self.assertEqual(res["ext_vol"], 20000)

    def test_free_roll_position_state_machine_and_tos_sync(self) -> None:
        dates = pd.bdate_range("2026-06-01", periods=80)
        spy = pd.Series([500.0 + i * 0.5 for i in range(80)], index=dates)
        # Ticker A: entry 100, stop 95 (risk 5), now at 111 (+2.2R -> triggers LOCK_AND_FREE_ROLL)
        df_a = pd.DataFrame(
            {"Open": [100.0] * 79 + [110.0], "High": [101.0] * 79 + [112.0], "Low": [99.0] * 79 + [109.5], "Close": [100.0] * 79 + [111.0], "Volume": [2e6] * 80},
            index=dates,
        )
        # Ticker B: entry 200, stop 200 (RISK_FREE!), now at 215 -> 0 Open Risk
        df_b = pd.DataFrame(
            {"Open": [205.0] * 80, "High": [216.0] * 80, "Low": [204.0] * 80, "Close": [205.0] * 79 + [215.0], "Volume": [2e6] * 80},
            index=dates,
        )
        pos_cfg = {
            "accountEquity": 100000.0,
            "defaultRiskPct": 0.85,
            "maxOpenHeatPct": 3.0,
            "maxSinglePosPct": 30.0,
            "lockProfitR": 2.0,
            "positions": [
                {"symbol": "SPOT", "shares": 100, "entryPrice": 100.0, "stopPrice": 95.0},
                {"symbol": "ANET", "shares": 80, "entryPrice": 200.0, "stopPrice": 200.0, "initialStop": 192.0},
            ],
        }
        rep = evaluate_portfolio(pos_cfg, {"SPOT": df_a, "ANET": df_b}, spy, regime_status="GREEN")
        self.assertEqual(rep["summary"]["riskFreeCount"], 1)
        self.assertEqual(rep["summary"]["atRiskCount"], 1)
        self.assertEqual(rep["summary"]["openHeatPct"], 0.5)  # Only SPOT's $500 risk counts!
        by_sym = {p["symbol"]: p for p in rep["positions"]}
        self.assertEqual(by_sym["SPOT"]["verdictCode"], "LOCK_AND_FREE_ROLL")
        self.assertEqual(by_sym["ANET"]["verdictCode"], "HOLD_RISK_FREE")

        # Verify thinkorswim CSV parser + order builder
        sample_csv = "\n".join(
            [
                "Account Summary",
                "Net Liquidating Value,$120,000.00",
                "",
                "Equities",
                "Symbol,Description,Qty,Trade Price,Mark,Mark Value",
                "NVDA,NVIDIA CORP,+50,140.00,152.00,$7,600.00",
                "",
                "Working Orders",
                "Notes,Time Placed,Spread,Side,Qty,Pos Effect,Symbol,Exp,Strike,Type,PRICE,Order Type,TIF,Status",
                ",11/25/26,STOCK,SELL,-50,TO CLOSE,NVDA,,,STOCK,140.00,STP,GTC,WORKING",
            ]
        )
        parsed = parse_tos_statement_text(sample_csv)
        merged, _ = merge_tos_into_positions(pos_cfg, parsed)
        self.assertEqual(merged["accountEquity"], 120000.0)
        self.assertEqual(merged["positions"][0]["symbol"], "NVDA")
        self.assertEqual(merged["positions"][0]["stopPrice"], 140.0)

        tos_ord = build_tos_order_plan("SPOT", close=616.5, adr20_pct=3.5, dist_ema20_atr=1.1, ema10=610.0, ema20=602.0, stop_price=595.0)
        self.assertEqual(tos_ord["orderMode"], "BREAKOUT_STP_LMT")
        self.assertIn("STP", tos_ord["primaryClipboard"])
        self.assertIn("SELL -", tos_ord["ocoStopLeg"])

    def test_path_aware_backtest_and_multilot_journal(self) -> None:
        dates = pd.bdate_range("2026-11-16", periods=7)
        spy = pd.DataFrame({"Close": [500, 501, 502, 502, 503, 504, 505]}, index=dates)

        # Case 1: Hits stop on day 1 (low=95 <= stop 96) then bounces to 108 -> must record stop-out (-1.0R)!
        df_stopped = pd.DataFrame(
            {
                "Open": [100, 99, 100, 103, 105, 107, 108],
                "High": [101, 100, 102, 105, 107, 109, 110],
                "Low": [99, 95, 99, 102, 104, 106, 107],
                "Close": [100, 98, 101, 104, 106, 108, 109],
                "Volume": [1e6] * 7,
            },
            index=dates,
        )
        m_stop = evaluate_ticker_window(df_stopped, spy, "2026-11-16", entry_close=100.0, stop_price=96.0, lock_r=2.0)
        self.assertTrue(m_stop["stop_hit"])
        self.assertEqual(m_stop["realized_r"], -1.0)
        self.assertEqual(classify_verdict("跟踪", m_stop), "错了")

        # Case 2: Hits +2.0R (108) on day 2, unlocks Free Roll, then dips to breakeven 100 -> realizes +1.0R!
        df_freeroll = pd.DataFrame(
            {
                "Open": [100, 102, 105, 103, 101, 101, 102],
                "High": [101, 105, 109, 104, 102, 102, 103],
                "Low": [99, 101, 104, 99.5, 100, 100, 101],
                "Close": [100, 104, 108, 100, 101, 101, 102],
                "Volume": [1e6] * 7,
            },
            index=dates,
        )
        m_free = evaluate_ticker_window(df_freeroll, spy, "2026-11-16", entry_close=100.0, stop_price=96.0, lock_r=2.0)
        self.assertFalse(m_free["stop_hit"])
        self.assertTrue(m_free["free_roll_unlocked"])
        self.assertEqual(m_free["realized_r"], 1.0)
        self.assertEqual(classify_verdict("跟踪", m_free), "对了")

        # Multi-lot journal aggregation
        j_df = pd.DataFrame(
            [
                {"trade_id": "T1", "symbol": "NVDA", "entry_date": "2026-01-10", "exit_date": "2026-01-15", "direction": "LONG", "entry_price": 100.0, "initial_stop": 95.0, "stop_price": 95.0, "exit_price": 110.0, "shares": 50, "mfe_price": 111.0, "mae_price": 99.0},
                {"trade_id": "T1", "symbol": "NVDA", "entry_date": "2026-01-10", "exit_date": "2026-01-25", "direction": "LONG", "entry_price": 100.0, "initial_stop": 95.0, "stop_price": 100.0, "exit_price": 120.0, "shares": 50, "mfe_price": 122.0, "mae_price": 99.0},
            ]
        )
        agg = aggregate_lots_by_trade(j_df)
        self.assertEqual(len(agg), 1)
        self.assertAlmostEqual(float(agg["r_mult"].iloc[0]), 3.0)  # 0.5 * 2R + 0.5 * 4R
        self.assertTrue(bool(agg["free_roll"].iloc[0]))


if __name__ == "__main__":
    unittest.main()
