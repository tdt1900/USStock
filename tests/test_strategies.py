"""Tests for switchable 3-strategy system (SNIPER_EP, SNAPBACK_BURST, CLASSIC_MOAT)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
from fastapi.testclient import TestClient

from usstock.domain.strategies import (
    apply_strategy_profile,
    detect_burst_signals,
    evaluate_burst_exit,
    get_strategy_profile,
    list_strategy_profiles,
    select_burst_candidates,
)
from usstock.market.indicators import add_indicators
from usstock.portal import app as portal_app


class TestStrategies(unittest.TestCase):
    def test_profiles_list_and_apply(self) -> None:
        profs = list_strategy_profiles("SNAPBACK_BURST")
        self.assertEqual([p["id"] for p in profs], ["SNIPER_EP", "SNAPBACK_BURST", "CLASSIC_MOAT"])
        self.assertTrue(next(p for p in profs if p["id"] == "SNAPBACK_BURST")["active"])

        cfg: dict = {}
        prof = apply_strategy_profile(cfg, "SNIPER_EP")
        self.assertEqual(prof["id"], "SNIPER_EP")
        self.assertEqual(cfg["maxSinglePosPct"], 90.0)
        self.assertEqual(cfg["defaultRiskPct"], 2.5)

    def test_detect_ep_and_snapback_signals(self) -> None:
        idx = pd.bdate_range("2026-08-01", periods=60)
        # EP burst on last day: gap +6%, high vol 3x, green close near high
        closes = [100.0] * 59 + [109.0]
        opens = [99.8] * 59 + [106.0]
        highs = [100.5] * 59 + [110.0]
        lows = [99.2] * 59 + [105.5]
        vols = [1_000_000] * 59 + [3_000_000]
        df_ep = add_indicators(pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols}, index=idx))
        res_ep = detect_burst_signals(df_ep)
        self.assertTrue(res_ep["ep_burst"])
        self.assertGreater(res_ep["ep_score"], 10.0)

        # Snapback burst: strong 20d uptrend, 2 red pullback days touching EMA20, green engulf breakout
        sb_c = [80.0 + i * 0.5 for i in range(56)] + [107.0, 105.0, 104.5, 108.5]
        sb_o = [c - 0.2 for c in sb_c[:56]] + [108.0, 106.8, 105.5, 104.8]
        sb_h = [max(o, c) + 0.5 for o, c in zip(sb_o, sb_c, strict=True)]
        sb_l = [min(o, c) - 0.6 for o, c in zip(sb_o, sb_c, strict=True)]
        df_sb = add_indicators(pd.DataFrame({"Open": sb_o, "High": sb_h, "Low": sb_l, "Close": sb_c, "Volume": [1_000_000] * 60}, index=idx))
        res_sb = detect_burst_signals(df_sb)
        self.assertTrue(res_sb["snapback_burst"])

    def test_burst_exit_state_machine(self) -> None:
        prof = get_strategy_profile("SNIPER_EP")
        # Dead money cut at T+2
        v_dm = evaluate_burst_exit(sym="NVDA", shares_txt="100", entry=100.0, stop=95.5, close=100.5, days_held=2, low_prev=99.0, profile=prof)
        self.assertEqual(v_dm[0], "DEAD_MONEY_CUT")
        # Trail lock after +5%
        v_tr = evaluate_burst_exit(sym="NVDA", shares_txt="100", entry=100.0, stop=95.5, close=106.0, days_held=2, low_prev=103.0, profile=prof)
        self.assertEqual(v_tr[0], "TRAIL_LOCKED")
        # Burst target at +15%
        v_tg = evaluate_burst_exit(sym="NVDA", shares_txt="100", entry=100.0, stop=95.5, close=116.0, days_held=2, low_prev=110.0, profile=prof)
        self.assertEqual(v_tg[0], "BURST_TARGET_HIT")
        # Time exit at T+5
        v_tm = evaluate_burst_exit(sym="NVDA", shares_txt="100", entry=100.0, stop=95.5, close=103.0, days_held=5, low_prev=101.0, profile=prof)
        self.assertEqual(v_tm[0], "TIME_EXIT")

    def test_select_burst_candidates_slot_cap(self) -> None:
        scan = {
            "A": {"close": 100.0, "adr20": 4.0, "ep_burst": True, "ep_score": 25.0, "themes": ["AI"]},
            "B": {"close": 50.0, "adr20": 5.0, "ep_burst": True, "ep_score": 18.0, "themes": ["Cloud"]},
        }
        picked, _ = select_burst_candidates(scan, {"AI"}, set(), get_strategy_profile("SNIPER_EP"))
        self.assertEqual(len(picked), 1)
        self.assertEqual(picked[0]["symbol"], "A")

    def test_portal_strategy_switch_route(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "positions.json"
            pfile.write_text(json.dumps({"accountEquity": 100000.0, "positions": []}), encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.positions.POSITIONS_PATH", pfile),
            ):
                client = TestClient(portal_app.create_app())
                r = client.post("/positions/strategy", data={"profile_id": "SNAPBACK_BURST", "next_url": "/battle"}, follow_redirects=False)
                self.assertEqual(r.status_code, 303)
                self.assertIn("/battle?flash=", r.headers["location"])
                saved = json.loads(pfile.read_text(encoding="utf-8"))
                self.assertEqual(saved["strategyProfile"], "SNAPBACK_BURST")
                self.assertEqual(saved["maxSinglePosPct"], 75.0)
                battle_html = client.get("/battle").text
                self.assertIn("EP 单票重仓狙击", battle_html)
                self.assertIn("强势股急杀反包", battle_html)
                self.assertIn("稳健护城河波段", battle_html)

    def test_default_strategy_fallback_breakeven_atomic_and_burst_slot_deduction(self) -> None:
        from usstock.domain.battle import generate_battle_plan
        from usstock.domain.positions import evaluate_portfolio

        idx = pd.bdate_range("2026-08-01", periods=70)
        df = pd.DataFrame(
            {"Open": [100.0] * 70, "High": [102.0] * 70, "Low": [99.0] * 70, "Close": [100.0] * 70, "Volume": [1e6] * 70},
            index=idx,
        )
        # 1) Missing strategyProfile falls back to SNIPER_EP (triggers T+5 TIME_EXIT)
        pos_cfg = {
            "accountEquity": 100000.0,
            "defaultRiskPct": 2.5,
            "maxOpenHeatPct": 2.5,
            "maxSinglePosPct": 90.0,
            "lockProfitR": 2.5,
            "positions": [{"symbol": "NVDA", "shares": 100, "entryPrice": 98.0, "stopPrice": 98.0, "initialStop": 94.0, "entryDate": idx[-6].strftime("%Y-%m-%d")}],
        }
        with (
            mock.patch("usstock.domain.positions.load_themes_config", return_value={}),
            mock.patch("usstock.domain.positions.load_universe_config", return_value={}),
        ):
            ev = evaluate_portfolio(pos_cfg, {"NVDA": df}, df["Close"], regime_status="GREEN")
        self.assertEqual(ev["positions"][0]["verdictCode"], "TIME_EXIT")

        # 2) Breakeven stop update performs a single atomic mutate_positions_config call
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "positions.json"
            pfile.write_text(json.dumps(pos_cfg | {"positions": [{"symbol": "NVDA", "shares": 100, "entryPrice": 98.0, "stopPrice": 94.0}]}), encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.positions.POSITIONS_PATH", pfile),
                mock.patch("usstock.portal.app.mutate_positions_config", wraps=portal_app.mutate_positions_config) as m_mut,
            ):
                client = TestClient(portal_app.create_app())
                r = client.post("/positions/stop", data={"symbol": "NVDA", "mode": "breakeven"}, follow_redirects=False)
                self.assertEqual(r.status_code, 303)
                self.assertEqual(m_mut.call_count, 1)
            saved = json.loads(pfile.read_text(encoding="utf-8"))
            self.assertEqual(saved["positions"][0]["stopPrice"], 98.0)
            self.assertEqual(saved["positions"][0]["initialStop"], 94.0)

        # 3) SNIPER_EP with 1 breakeven open position deducts slot_cap -> DEFENSE_LOCKED
        with (
            mock.patch("usstock.domain.battle.load_positions_config", return_value=pos_cfg),
            mock.patch("usstock.domain.battle.load_active_universe", return_value=(["NVDA"], {})),
            mock.patch("usstock.domain.battle.load_universe_config", return_value={}),
            mock.patch("usstock.domain.battle.load_themes_config", return_value={}),
            mock.patch("usstock.domain.battle.compute_market_regime", return_value={"regime": {"status": "GREEN", "label": "GREEN"}, "asOf": idx[-1].strftime("%Y-%m-%d")}),
        ):
            plan = generate_battle_plan(use_cache=True, save=False, ohlcv_override={"SPY": df, "NVDA": df})
        self.assertEqual(plan["mode"], "DEFENSE_LOCKED")
        self.assertEqual(plan["budget"]["maxSlots"], 0)
        self.assertIn("占满策略上限 1 槽", plan["modeNote"])


if __name__ == "__main__":
    unittest.main()
