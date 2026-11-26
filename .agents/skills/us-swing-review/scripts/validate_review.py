"""Strict validator gate for US daily swing review JSON (SSOT v1.0/v1.1) before HTML rendering."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List

ALLOWED_REGIME = {"GREEN", "YELLOW", "RED"}
ALLOWED_MODE = {"closing", "intraday_provisional"}
ALLOWED_TIER = {"T1", "T2", "伴生", "脉冲"}
ALLOWED_STAGE = {"启动", "发酵", "加速", "高潮", "分歧", "退潮·初退", "退潮·深退", "退潮·退尽"}
ALLOWED_PREV_STATUS = {"延续", "高位分化", "退潮", "—"}
ALLOWED_CURR_STATUS = {"延续", "高位分化", "退潮"}
ALLOWED_PARTICIPATION = {"跟踪", "观察", "降权", "不宜新开"}
ALLOWED_FADE_SUB = {"可修复分歧", "向退潮过渡", "退潮·初退", "退潮·深退", "退潮·退尽"}
ALLOWED_FADE_REASON = {"利好兑现", "逻辑证伪", "拥挤估值回调", "宏观利率压制", "业绩不及预期", "资金高低切"}
ANTI_CHASE_KEYWORDS = ("回踩", "不追高", "勿追高", "回调", "低吸")

REQUIRED_TOP = [
    "schemaVersion",
    "date",
    "mode",
    "subtitle",
    "regime",
    "benchmarks",
    "sectorEtfs",
    "marketFeatures",
    "mainlines",
    "fadingThemes",
    "focusList",
    "avoidWarnings",
    "highRvolWatch",
    "nextDayPlan",
    "conclusion",
]


def _extract_ratio_denom(ratio_str: str) -> int | None:
    m = re.search(r"(\d+)\s*/\s*(\d+)", str(ratio_str))
    return int(m.group(2)) if m else None


def validate_review_dict(data: dict) -> List[str]:
    errors: List[str] = []

    for k in REQUIRED_TOP:
        if k not in data:
            errors.append(f"Missing required top-level key: {k}")
    if errors:
        return errors

    ver = data.get("schemaVersion")
    if ver not in ("1.0", "1.1"):
        errors.append(f"schemaVersion must be '1.0' or '1.1', got {ver}")
    mode = data.get("mode")
    if mode not in ALLOWED_MODE:
        errors.append(f"Invalid mode: {mode}")
    if mode == "closing" and "暂定" in str(data.get("subtitle", "")):
        errors.append("Closing review subtitle must not contain '暂定'")

    regime = data.get("regime", {})
    r_status = regime.get("status")
    if r_status not in ALLOWED_REGIME:
        errors.append(f"Invalid regime.status: {r_status}")

    # Portfolio Open Heat gate check
    port_sum = data.get("portfolioSummary")
    heat_locked = False
    if isinstance(port_sum, dict):
        open_heat = float(port_sum.get("openHeatPct", 0.0))
        max_heat = float(port_sum.get("maxOpenHeatPct", 3.0))
        if open_heat >= max_heat:
            heat_locked = True

    # Mainlines checks
    mainline_names = set()
    t1_cnt = 0
    t2_cnt = 0
    for i, m in enumerate(data.get("mainlines", [])):
        name = str(m.get("theme", "")).strip()
        if not name:
            errors.append(f"mainlines[{i}]: empty theme name")
        mainline_names.add(name)
        tier = m.get("tier")
        if tier not in ALLOWED_TIER:
            errors.append(f"mainlines[{i}] ({name}): invalid tier '{tier}'")
        if tier == "T1":
            t1_cnt += 1
        elif tier == "T2":
            t2_cnt += 1

        denom = _extract_ratio_denom(m.get("upTodayRatio", ""))
        if ver == "1.1" and tier in ("T1", "T2") and denom is not None and denom < 3:
            errors.append(f"Redline violation: mainlines[{i}] ({name}) has too few active stocks ({denom} < 3) for {tier}")

        if m.get("stage") not in ALLOWED_STAGE:
            errors.append(f"mainlines[{i}] ({name}): invalid stage '{m.get('stage')}'")
        if m.get("prevStatus") not in ALLOWED_PREV_STATUS:
            errors.append(f"mainlines[{i}] ({name}): invalid prevStatus '{m.get('prevStatus')}'")
        if m.get("currStatus") not in ALLOWED_CURR_STATUS:
            errors.append(f"mainlines[{i}] ({name}): invalid currStatus '{m.get('currStatus')}'")
        part = m.get("participation")
        if part not in ALLOWED_PARTICIPATION:
            errors.append(f"mainlines[{i}] ({name}): invalid participation '{part}'")
        if r_status == "RED" and part == "跟踪":
            errors.append(f"Redline violation: regime is RED, mainline '{name}' participation cannot be '跟踪' (max '观察')")
        for req_txt in ("keyValidation", "falsification"):
            val = str(m.get(req_txt, "")).strip()
            if not val or val == "—":
                errors.append(f"mainlines[{i}] ({name}): '{req_txt}' must be non-empty")

    if t1_cnt > 2:
        errors.append(f"Redline violation: T1 mainlines count is {t1_cnt} (max 2)")
    if t2_cnt > 2:
        errors.append(f"Redline violation: T2 mainlines count is {t2_cnt} (max 2)")

    # Fading themes checks & mutual exclusion
    for i, f in enumerate(data.get("fadingThemes", [])):
        name = str(f.get("theme", "")).strip()
        if name in mainline_names:
            errors.append(f"Redline violation: theme '{name}' appears in both mainlines and fadingThemes")
        if f.get("subStage") not in ALLOWED_FADE_SUB:
            errors.append(f"fadingThemes[{i}] ({name}): invalid subStage '{f.get('subStage')}'")
        if f.get("reason") not in ALLOWED_FADE_REASON:
            errors.append(f"fadingThemes[{i}] ({name}): invalid reason '{f.get('reason')}'")

    # Focus list checks (including numeric ADR stop-width, High-ADR >=2.2%, Open Heat lock, and anti-chasing!)
    for i, s in enumerate(data.get("focusList", [])):
        sym = str(s.get("symbol", "")).strip()
        part = s.get("participation")
        if part not in ALLOWED_PARTICIPATION:
            errors.append(f"focusList[{i}] ({sym}): invalid participation '{part}'")
        if r_status == "RED" and part == "跟踪":
            errors.append(f"Redline violation: regime is RED, focusList '{sym}' participation cannot be '跟踪'")
        if heat_locked and part == "跟踪":
            errors.append(f"Redline violation: Open Portfolio Heat >= maxOpenHeatPct, focusList '{sym}' cannot be '跟踪'")

        close_p = s.get("close")
        stop_p = s.get("stopPrice")
        adr_pct = s.get("adr20Pct")
        dist_atr = s.get("dist20emaAtr", 0.0)
        entry_plan = str(s.get("entryPlan", ""))

        if not isinstance(close_p, (int, float)) or not isinstance(stop_p, (int, float)) or stop_p <= 0 or stop_p >= close_p:
            errors.append(f"focusList[{i}] ({sym}): invalid stopPrice ({stop_p}) vs close ({close_p})")
        else:
            if isinstance(adr_pct, (int, float)) and adr_pct > 0:
                if ver == "1.1" and adr_pct < 2.2:
                    errors.append(f"Redline violation: focusList[{i}] ({sym}) adr20Pct={adr_pct}% is below 2.2% High-ADR threshold")
                stop_pct = (close_p - stop_p) / close_p * 100.0
                ratio_adr = stop_pct / adr_pct
                if part == "跟踪" and ratio_adr > 1.25:
                    errors.append(
                        f"Redline violation: focusList[{i}] ({sym}) stop width {ratio_adr:.2f}x ADR exceeds 1.25x ADR limit for '跟踪'"
                    )

        # Redline 6: Anti-chasing gate (> 2.0x ATR above 20EMA)
        if isinstance(dist_atr, (int, float)) and dist_atr > 2.0:
            if not any(kw in entry_plan for kw in ANTI_CHASE_KEYWORDS):
                errors.append(
                    f"Redline violation: focusList[{i}] ({sym}) dist20emaAtr={dist_atr} (>2.0x ATR) must state pullback/anti-chase in entryPlan"
                )
            tos_ord = s.get("tosOrder")
            if isinstance(tos_ord, dict) and tos_ord.get("orderMode") == "BREAKOUT_STP_LMT":
                errors.append(
                    f"Redline violation: focusList[{i}] ({sym}) dist20emaAtr={dist_atr} (>2.0x ATR) cannot use BREAKOUT_STP_LMT chasing order"
                )

        # Mutual exclusion check on WedgePop + EMACrossback in v1.1
        setups = set(s.get("setups", []))
        if ver == "1.1" and "WedgePop" in setups and "EMACrossback" in setups:
            errors.append(f"focusList[{i}] ({sym}): WedgePop and EMACrossback are mutually exclusive setups")

    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate US daily review JSON against SSOT rules.")
    parser.add_argument("json_path", help="Path to data/daily/YYYY-MM-DD.json")
    args = parser.parse_args()

    path = Path(args.json_path)
    if not path.exists():
        print(f"[ERROR] File not found: {path}", file=sys.stderr)
        sys.exit(1)

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    errors = validate_review_dict(data)
    if errors:
        print(f"[FAIL] Validation failed for {path.name} ({len(errors)} error(s)):")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)

    print(f"[OK] {path.name} passed all SSOT schema & redline checks.")


if __name__ == "__main__":
    main()
