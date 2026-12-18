"""SSOT daily review validator (9 numerical redlines) and draft generator."""

from __future__ import annotations

import re
from typing import Any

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

REQUIRED_TOP = (
    "schemaVersion", "date", "mode", "subtitle", "regime", "benchmarks",
    "sectorEtfs", "marketFeatures", "mainlines", "fadingThemes", "focusList",
    "avoidWarnings", "highRvolWatch", "nextDayPlan", "conclusion",
)


def _extract_ratio_denom(ratio_str: str) -> int | None:
    m = re.search(r"(\d+)\s*/\s*(\d+)", str(ratio_str))
    return int(m.group(2)) if m else None


def _validate_mainlines(data: dict[str, Any], ver: str, r_status: str) -> tuple[list[str], set[str]]:
    errors: list[str] = []
    names: set[str] = set()
    t1_cnt, t2_cnt = 0, 0
    for i, m in enumerate(data.get("mainlines", [])):
        name = str(m.get("theme", "")).strip()
        if not name:
            errors.append(f"mainlines[{i}]: empty theme name")
        names.add(name)
        tier = m.get("tier")
        if tier not in ALLOWED_TIER:
            errors.append(f"mainlines[{i}] ({name}): invalid tier '{tier}'")
        t1_cnt += 1 if tier == "T1" else 0
        t2_cnt += 1 if tier == "T2" else 0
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
            errors.append(f"Redline violation: regime is RED, mainline '{name}' participation cannot be '跟踪'")
        for req_txt in ("keyValidation", "falsification"):
            val = str(m.get(req_txt, "")).strip()
            if not val or val == "—":
                errors.append(f"mainlines[{i}] ({name}): '{req_txt}' must be non-empty")
    if t1_cnt > 2:
        errors.append(f"Redline violation: T1 mainlines count is {t1_cnt} (max 2)")
    if t2_cnt > 2:
        errors.append(f"Redline violation: T2 mainlines count is {t2_cnt} (max 2)")
    return errors, names


def _validate_focus_item(i: int, s: dict[str, Any], ver: str, r_status: str, heat_locked: bool) -> list[str]:
    errors: list[str] = []
    sym = str(s.get("symbol", "")).strip()
    part = s.get("participation")
    if part not in ALLOWED_PARTICIPATION:
        errors.append(f"focusList[{i}] ({sym}): invalid participation '{part}'")
    if r_status == "RED" and part == "跟踪":
        errors.append(f"Redline violation: regime is RED, focusList '{sym}' participation cannot be '跟踪'")
    if heat_locked and part == "跟踪":
        errors.append(f"Redline violation: Open Portfolio Heat >= maxOpenHeatPct, focusList '{sym}' cannot be '跟踪'")

    close_p, stop_p, adr_pct = s.get("close"), s.get("stopPrice"), s.get("adr20Pct")
    if not isinstance(close_p, (int, float)) or not isinstance(stop_p, (int, float)) or stop_p <= 0 or stop_p >= close_p:
        errors.append(f"focusList[{i}] ({sym}): invalid stopPrice ({stop_p}) vs close ({close_p})")
    elif isinstance(adr_pct, (int, float)) and adr_pct > 0:
        if ver == "1.1" and adr_pct < 2.2:
            errors.append(f"Redline violation: focusList[{i}] ({sym}) adr20Pct={adr_pct}% is below 2.2% High-ADR threshold")
        ratio_adr = ((close_p - stop_p) / close_p * 100.0) / adr_pct
        if part == "跟踪" and ratio_adr > 1.25:
            errors.append(f"Redline violation: focusList[{i}] ({sym}) stop width {ratio_adr:.2f}x ADR exceeds 1.25x ADR limit")

    dist_atr = s.get("dist20emaAtr", 0.0)
    if isinstance(dist_atr, (int, float)) and dist_atr > 2.0:
        if not any(kw in str(s.get("entryPlan", "")) for kw in ANTI_CHASE_KEYWORDS):
            errors.append(f"Redline violation: focusList[{i}] ({sym}) dist20emaAtr={dist_atr} (>2.0x ATR) must state pullback/anti-chase")
        tos_ord = s.get("tosOrder")
        if isinstance(tos_ord, dict) and tos_ord.get("orderMode") == "BREAKOUT_STP_LMT":
            errors.append(f"Redline violation: focusList[{i}] ({sym}) dist20emaAtr={dist_atr} cannot use BREAKOUT_STP_LMT")

    setups = set(s.get("setups", []))
    if ver == "1.1" and "WedgePop" in setups and "EMACrossback" in setups:
        errors.append(f"focusList[{i}] ({sym}): WedgePop and EMACrossback are mutually exclusive setups")
    return errors


def validate_review_dict(data: dict[str, Any]) -> list[str]:
    errors = [f"Missing required top-level key: {k}" for k in REQUIRED_TOP if k not in data]
    if errors:
        return errors

    ver = str(data.get("schemaVersion", ""))
    if ver not in ("1.0", "1.1"):
        errors.append(f"schemaVersion must be '1.0' or '1.1', got {ver}")
    mode = data.get("mode")
    if mode not in ALLOWED_MODE:
        errors.append(f"Invalid mode: {mode}")
    if mode == "closing" and "暂定" in str(data.get("subtitle", "")):
        errors.append("Closing review subtitle must not contain '暂定'")

    r_status = str((data.get("regime") or {}).get("status", ""))
    if r_status not in ALLOWED_REGIME:
        errors.append(f"Invalid regime.status: {r_status}")

    port_sum = data.get("portfolioSummary")
    heat_locked = isinstance(port_sum, dict) and float(port_sum.get("openHeatPct", 0.0)) >= float(port_sum.get("maxOpenHeatPct", 3.0))

    ml_errs, mainline_names = _validate_mainlines(data, ver, r_status)
    errors.extend(ml_errs)

    for i, f in enumerate(data.get("fadingThemes", [])):
        name = str(f.get("theme", "")).strip()
        if name in mainline_names:
            errors.append(f"Redline violation: theme '{name}' appears in both mainlines and fadingThemes")
        if f.get("subStage") not in ALLOWED_FADE_SUB:
            errors.append(f"fadingThemes[{i}] ({name}): invalid subStage '{f.get('subStage')}'")
        if f.get("reason") not in ALLOWED_FADE_REASON:
            errors.append(f"fadingThemes[{i}] ({name}): invalid reason '{f.get('reason')}'")

    for i, s in enumerate(data.get("focusList", [])):
        errors.extend(_validate_focus_item(i, s, ver, r_status, heat_locked))

    return errors
