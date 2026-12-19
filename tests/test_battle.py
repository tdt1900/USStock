"""Unit & Portal integration tests for Daily Live Battle Plan (<5 picks) and Broker adapters."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from usstock.core.io import atomic_write_json, read_json
from usstock.domain.battle import (
    MAX_BATTLE_PICKS,
    _select_battle_candidates,
    evaluate_pick_live_state,
    load_battle_plan,
    mark_pick_filled,
    mark_pick_skipped,
    refresh_battle_live,
)
from usstock.domain.broker import BrokerOrderRequest, get_active_broker, list_broker_adapters
from usstock.portal import app as portal_app


def _make_scan_entry(sym: str, *, score: float, theme: str, dist_atr: float = 0.8, adr: float = 4.0) -> dict:
    return {
        "symbol": sym,
        "close": 100.0,
        "adr20": adr,
        "uptrend": True,
        "dist_ema20_atr": dist_atr,
        "swing_stop": 96.5,
        "ema10": 99.0,
        "ema20": 97.5,
        "pivot_high": 101.0,
        "score": score,
        "tags": ["WedgePop"],
        "themes": [theme],
        "moat_tier": "CORE_MOAT",
    }


def _sample_battle_doc(trade_date: str = "2026-12-18") -> dict:
    return {
        "date": trade_date,
        "asOfDaily": "2026-12-17",
        "generatedAt": "2026-12-18 08:45 ET",
        "refreshedAt": "",
        "mode": "ACTIVE_HUNT",
        "modeNote": "今日锁定 2 只高胜率狙击标的",
        "regime": {"status": "GREEN", "label": "GREEN (绿灯 · 顺风进攻)"},
        "broker": get_active_broker("manual_tos").status(),
        "budget": {
            "accountEquity": 100000.0,
            "defaultRiskPct": 0.85,
            "openHeatPct": 0.5,
            "maxOpenHeatPct": 3.0,
            "remainingHeatPct": 2.5,
            "maxSlots": 2,
            "usedSlots": 0,
            "remainingSlots": 2,
        },
        "picks": [
            {
                "symbol": "NVDA",
                "slot": "A1",
                "slotTier": "PRIMARY",
                "rankScore": 88.5,
                "moatTier": "CORE_MOAT",
                "themes": ["AI算力"],
                "themeResonance": "🔥主线共振",
                "setups": ["WedgePop"],
                "refClose": 100.0,
                "adr20Pct": 4.0,
                "dist20emaAtr": 0.8,
                "earningsDays": 30,
                "orderMode": "BREAKOUT_STP_LMT",
                "entryTrigger": 101.0,
                "limitCap": 102.0,
                "stopPrice": 96.5,
                "stopVsAdr": "1.11x ADR",
                "lockTargetPrice": 110.0,
                "target3R": 114.5,
                "plannedShares": 188,
                "plannedRiskPct": 0.85,
                "plannedPosPct": 19.0,
                "tosOrder": {
                    "primaryClipboard": "BUY +188 NVDA @102.00 STP 101.00 GTC",
                    "ocoStopLeg": "SELL -188 NVDA @96.50 STP GTC",
                    "ocoLockLeg": "SELL -94 NVDA @110.00 LMT GTC",
                },
                "livePrice": None,
                "liveChgPct": None,
                "liveExtVol": None,
                "liveTs": "",
                "distToTriggerPct": None,
                "state": "ARMED",
                "stateLabel": "待触发",
                "fillPrice": None,
                "filledShares": None,
                "filledAt": None,
                "skipReason": "",
            }
        ],
        "excluded": [],
        "positionAlerts": [],
        "alertedStates": {},
    }


class TestBattleAndBroker(unittest.TestCase):
    def test_broker_adapters_manual_and_stubs(self) -> None:
        manual = get_active_broker("manual_tos")
        self.assertFalse(manual.is_live_api)
        res = manual.submit_oco_order(
            BrokerOrderRequest("NVDA", 100, "BREAKOUT_STP_LMT", 101.0, 102.0, 96.5, 110.0, 50)
        )
        self.assertTrue(res.ok)
        self.assertIn("STP 101.00", res.clipboard["primary"])

        schwab = get_active_broker("schwab")
        self.assertTrue(schwab.is_live_api)
        with self.assertRaises(NotImplementedError):
            schwab.submit_oco_order(BrokerOrderRequest("NVDA", 100, "BREAKOUT_STP_LMT", 101.0, 102.0, 96.5, 110.0, 50))

        adapters = list_broker_adapters()
        self.assertEqual({a["provider"] for a in adapters}, {"manual_tos", "schwab", "ibkr"})

    def test_strict_under_five_selection_theme_cap_and_earnings_filter(self) -> None:
        scan = {
            "S1": _make_scan_entry("S1", score=95.0, theme="AI"),
            "S2": _make_scan_entry("S2", score=92.0, theme="AI"),
            "S3": _make_scan_entry("S3", score=90.0, theme="AI"),  # Blocked by MAX_PER_THEME=2
            "EARN": _make_scan_entry("EARN", score=99.0, theme="Cloud"),  # Blocked by earnings <=5d
            "EXT": _make_scan_entry("EXT", score=98.0, theme="Cloud", dist_atr=2.6),  # Blocked by extended ATR
            "C1": _make_scan_entry("C1", score=86.0, theme="Cloud"),
            "C2": _make_scan_entry("C2", score=84.0, theme="Power"),
            "C3": _make_scan_entry("C3", score=80.0, theme="Bio"),
        }
        selected, excluded = _select_battle_candidates(
            scan,
            {"AI", "Cloud"},
            held_syms=set(),
            as_of="2026-12-18",
            check_earnings=True,
            earnings_days_map={"EARN": 3, "S1": 20, "S2": 25, "S3": 25, "C1": 30, "C2": 30, "C3": 30},
        )
        self.assertLessEqual(len(selected), MAX_BATTLE_PICKS)
        self.assertEqual(len(selected), 4)
        syms = [s["symbol"] for s in selected]
        self.assertNotIn("EARN", syms)
        self.assertNotIn("EXT", syms)
        self.assertNotIn("S3", syms)
        self.assertTrue(any(e["symbol"] == "EARN" for e in excluded))
        self.assertTrue(any(e["symbol"] == "S3" for e in excluded))

    def test_live_state_machine_transitions(self) -> None:
        pick = {"orderMode": "BREAKOUT_STP_LMT", "entryTrigger": 100.0, "limitCap": 101.5, "stopPrice": 96.0, "state": "ARMED"}
        self.assertEqual(evaluate_pick_live_state(pick, 98.0)[0], "ARMED")
        self.assertEqual(evaluate_pick_live_state(pick, 99.5)[0], "NEAR_TRIGGER")
        self.assertEqual(evaluate_pick_live_state(pick, 100.5)[0], "TRIGGERED")
        self.assertEqual(evaluate_pick_live_state(pick, 102.0)[0], "CHASING_VOID")
        self.assertEqual(evaluate_pick_live_state(pick, 95.5)[0], "INVALIDATED")

        pb = {"orderMode": "PULLBACK_LIMIT", "entryTrigger": 100.0, "limitCap": 100.0, "stopPrice": 96.0, "state": "ARMED"}
        self.assertEqual(evaluate_pick_live_state(pb, 100.8)[0], "NEAR_TRIGGER")
        self.assertEqual(evaluate_pick_live_state(pb, 99.2)[0], "TRIGGERED")

    def test_refresh_dedup_alerts_and_fill_skip_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td) / "battle"
            pos_file = Path(td) / "positions.json"
            atomic_write_json(bdir / "2026-12-18.json", _sample_battle_doc("2026-12-18"))
            atomic_write_json(
                pos_file,
                {
                    "updatedAt": "2026-12-18",
                    "accountEquity": 100000.0,
                    "defaultRiskPct": 0.85,
                    "maxOpenHeatPct": 3.0,
                    "maxSinglePosPct": 30.0,
                    "lockProfitR": 2.0,
                    "positions": [
                        {"symbol": "MSFT", "shares": 20, "entryPrice": 400.0, "stopPrice": 390.0, "initialStop": 390.0}
                    ],
                },
            )
            moves = {
                "NVDA": {"price": 101.2, "chg_pct": 1.2, "ext_vol": 20000, "ts": "2026-12-18 09:35 ET"},
                "MSFT": {"price": 421.0, "chg_pct": 2.5, "ext_vol": 15000, "ts": "2026-12-18 09:35 ET"},
            }
            with mock.patch("usstock.domain.positions.POSITIONS_PATH", pos_file):
                doc1, alerts1 = refresh_battle_live("2026-12-18", save=True, base_dir=bdir, moves_override=moves)
                self.assertEqual(doc1["picks"][0]["state"], "TRIGGERED")
                self.assertEqual(len(alerts1), 2)  # NVDA triggered + MSFT +2R free roll ready
                # Second identical poll should not duplicate alerts
                _, alerts2 = refresh_battle_live("2026-12-18", save=True, base_dir=bdir, moves_override=moves)
                self.assertEqual(alerts2, [])

            # Mark filled -> writes to positions.json with initialStop & entryDate
            updated = mark_pick_filled(
                "2026-12-18", "NVDA", fill_price=101.25, shares=150, stop_price=96.5, base_dir=bdir, positions_path=pos_file
            )
            self.assertEqual(updated["picks"][0]["state"], "FILLED")
            self.assertEqual(updated["budget"]["usedSlots"], 1)
            pos_cfg = read_json(pos_file)
            nvda_pos = next(p for p in pos_cfg["positions"] if p["symbol"] == "NVDA")
            self.assertEqual(nvda_pos["initialStop"], 96.5)
            self.assertEqual(nvda_pos["entryDate"], "2026-12-18")

            # Test skip on a fresh doc
            atomic_write_json(bdir / "2026-12-19.json", _sample_battle_doc("2026-12-19"))
            skipped = mark_pick_skipped("2026-12-19", "NVDA", reason="高开无量", base_dir=bdir)
            self.assertEqual(skipped["picks"][0]["state"], "SKIPPED")
            self.assertEqual(skipped["picks"][0]["skipReason"], "高开无量")

    def test_portal_battle_page_and_apis(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td) / "battle"
            atomic_write_json(bdir / "2026-12-18.json", _sample_battle_doc("2026-12-18"))
            with (
                mock.patch.dict(os.environ, {"USSTOCK_PORTAL_TOKEN": ""}, clear=False),
                mock.patch("usstock.domain.battle.BATTLE_DIR", bdir),
                mock.patch("usstock.portal.views.BATTLE_DIR", bdir),
            ):
                client = TestClient(portal_app.create_app())
                r_page = client.get("/battle")
                self.assertEqual(r_page.status_code, 200)
                self.assertIn("今日实盘作战台", r_page.text)
                self.assertIn("NVDA", r_page.text)

                r_api = client.get("/api/battle")
                self.assertEqual(r_api.status_code, 200)
                self.assertEqual(len(r_api.json()["data"]["picks"]), 1)

                r_brokers = client.get("/api/brokers")
                self.assertEqual(r_brokers.status_code, 200)
                self.assertEqual(len(r_brokers.json()["brokers"]), 3)

    def test_refresh_strict_date_and_weighted_fill_merge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td) / "battle"
            pos_file = Path(td) / "positions.json"
            atomic_write_json(bdir / "2020-01-02.json", _sample_battle_doc("2020-01-02"))
            atomic_write_json(
                pos_file,
                {
                    "updatedAt": "2026-12-18",
                    "accountEquity": 100000.0,
                    "defaultRiskPct": 0.85,
                    "maxOpenHeatPct": 3.0,
                    "maxSinglePosPct": 30.0,
                    "lockProfitR": 2.0,
                    "positions": [
                        {"symbol": "NVDA", "shares": 100, "entryPrice": 90.0, "stopPrice": 85.0, "initialStop": 84.0, "entryDate": "2026-12-10"}
                    ],
                },
            )
            # strict_date=True must NOT return yesterday's doc when target date is missing
            missing_doc, _ = load_battle_plan("2026-12-19", base_dir=bdir, strict_date=True)
            self.assertIsNone(missing_doc)

            # Repeat fill on already-held NVDA merges weighted shares & entry while keeping original initialStop
            atomic_write_json(bdir / "2026-12-19.json", _sample_battle_doc("2026-12-19"))
            mark_pick_filled(
                "2026-12-19", "NVDA", fill_price=110.0, shares=100, stop_price=96.5, base_dir=bdir, positions_path=pos_file
            )
            pos_cfg = read_json(pos_file)
            nvda = next(p for p in pos_cfg["positions"] if p["symbol"] == "NVDA")
            self.assertEqual(nvda["shares"], 200)
            self.assertEqual(nvda["entryPrice"], 100.0)
            self.assertEqual(nvda["stopPrice"], 96.5)
            self.assertEqual(nvda["initialStop"], 84.0)
            self.assertEqual(nvda["entryDate"], "2026-12-10")


if __name__ == "__main__":
    unittest.main()
