"""Headless LLM daily review enricher (Gemini REST / OpenAI-compatible, pure stdlib, redline-guarded)."""

from __future__ import annotations

import copy
import json
import logging
import re
import threading
import urllib.error
import urllib.request
from typing import Any

from usstock.core.io import DAILY_DIR, atomic_write_json, list_json_dates, read_json
from usstock.core.secrets_store import get_secret
from usstock.domain.regime import build_daily_draft
from usstock.domain.review import validate_review_dict
from usstock.domain.tos import export_tos_watchlist

_LOG = logging.getLogger(__name__)
_STATE = threading.local()
_DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
_DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
_PLACEHOLDER_MARKERS = ("待 Agent", "待核实")


def get_last_llm_error() -> str:
    """Return the last LLM enrichment error reason recorded on the current thread."""
    return str(getattr(_STATE, "last_error", "") or "")


def _set_last_llm_error(msg: str) -> None:
    _STATE.last_error = msg.strip()


def _is_placeholder(text: Any) -> bool:
    s = str(text or "").strip()
    return (not s) or any(m in s for m in _PLACEHOLDER_MARKERS)


def _extract_json_block(text: str) -> dict[str, Any] | None:
    s = (text or "").strip()
    if not s:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, flags=re.S)
    candidate = fenced.group(1) if fenced else s
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(candidate[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _build_prompt(draft: dict[str, Any], prev_doc: dict[str, Any] | None) -> str:
    compact = {
        "date": draft.get("date"),
        "regime": draft.get("regime"),
        "portfolioSummary": {
            "openHeatPct": (draft.get("portfolioSummary") or {}).get("openHeatPct"),
            "canOpenNew": (draft.get("portfolioSummary") or {}).get("canOpenNew"),
            "gateNote": (draft.get("portfolioSummary") or {}).get("gateNote"),
        },
        "mainlines": [
            {"theme": m.get("theme"), "tier": m.get("tier"), "above20Pct": m.get("above20Pct"), "leaders": m.get("leaders")}
            for m in draft.get("mainlines", [])
        ],
        "focusList": [
            {
                "symbol": f.get("symbol"),
                "themes": f.get("themes"),
                "pct1d": f.get("pct1d"),
                "rvol": f.get("rvol"),
                "setups": f.get("setups"),
                "participation": f.get("participation"),
            }
            for f in draft.get("focusList", [])
        ],
        "highRvolWatch": [
            {"symbol": x.get("symbol"), "theme": x.get("theme"), "pct1d": x.get("pct1d"), "rvol": x.get("rvol")}
            for x in draft.get("highRvolWatch", [])
        ],
        "prevSummary": ((prev_doc or {}).get("conclusion") or {}).get("summary", ""),
    }
    return (
        "你是美股护城河高弹性波段复盘助手。基于以下收盘量化草稿，只返回严格 JSON（不要 Markdown 说明），"
        "字段如下：\n"
        '{"mainlineCatalysts": {"主线名": "简短催化/资金逻辑"}, '
        '"focusCatalysts": {"代码": "简短技术/催化点评"}, '
        '"highRvolNotes": {"代码": "简短放量异动解读"}, '
        '"avoidWarnings": [{"symbol": "代码", "reason": "简短风险标签", "detail": "具体避坑原因"}], '
        '"summary": "一句话收盘总评（严禁编造数字，不违背大盘红绿灯与Open Heat阀门）", '
        '"diffFromPrevDay": "对比上一交易日的变化"}\n'
        f"数据：\n{json.dumps(compact, ensure_ascii=False)}"
    )


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    cands = data.get("candidates") or []
    if not cands:
        return ""
    parts = ((cands[0].get("content") or {}).get("parts")) or []
    return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and not p.get("thought"))


def _call_openai_compat(prompt: str, api_key: str, base_url: str, model: str) -> str:
    url = f"{base_url.rstrip('/')}/chat/completions"
    body = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": "Output strict JSON only."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    choices = data.get("choices") or []
    if not choices:
        return ""
    return str(((choices[0].get("message") or {}).get("content")) or "")


def _clean_avoid_warnings(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, str]] = []
    for a in raw:
        if not isinstance(a, dict):
            continue
        sym = str(a.get("symbol", "")).upper().strip()
        reason = str(a.get("reason", "")).strip()
        detail = str(a.get("detail", "")).strip() or reason
        if sym and reason:
            cleaned.append({"symbol": sym, "reason": reason, "detail": detail})
    return cleaned[:4]


def _apply_narrative(draft: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(draft)
    ml_cat = payload.get("mainlineCatalysts") if isinstance(payload.get("mainlineCatalysts"), dict) else {}
    for m in out.get("mainlines", []):
        txt = str(ml_cat.get(m.get("theme"), "")).strip()
        if txt:
            m["catalyst"] = txt

    fc_cat = payload.get("focusCatalysts") if isinstance(payload.get("focusCatalysts"), dict) else {}
    for f in out.get("focusList", []):
        txt = str(fc_cat.get(f.get("symbol"), "")).strip()
        if txt:
            f["catalyst"] = txt

    rvol_notes = payload.get("highRvolNotes") if isinstance(payload.get("highRvolNotes"), dict) else {}
    for x in out.get("highRvolWatch", []):
        txt = str(rvol_notes.get(x.get("symbol"), "")).strip()
        if txt:
            x["note"] = txt

    cleaned_avoids = _clean_avoid_warnings(payload.get("avoidWarnings"))
    if cleaned_avoids:
        out["avoidWarnings"] = cleaned_avoids

    conc = out.setdefault("conclusion", {})
    if str(payload.get("summary") or "").strip():
        conc["summary"] = str(payload["summary"]).strip()
    if str(payload.get("diffFromPrevDay") or "").strip():
        conc["diffFromPrevDay"] = str(payload["diffFromPrevDay"]).strip()
    return out


def _preserve_existing_narrative(draft: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    """Keep previously enriched same-day narratives when LLM enrichment fails on regeneration."""
    if not isinstance(existing, dict):
        return draft
    out = copy.deepcopy(draft)
    old_ml = {str(m.get("theme", "")): str(m.get("catalyst", "")) for m in existing.get("mainlines", []) if isinstance(m, dict)}
    for m in out.get("mainlines", []):
        prev = old_ml.get(str(m.get("theme", "")), "")
        if not _is_placeholder(prev):
            m["catalyst"] = prev
    old_fc = {str(f.get("symbol", "")): str(f.get("catalyst", "")) for f in existing.get("focusList", []) if isinstance(f, dict)}
    for f in out.get("focusList", []):
        prev = old_fc.get(str(f.get("symbol", "")), "")
        if not _is_placeholder(prev):
            f["catalyst"] = prev
    old_rv = {str(x.get("symbol", "")): str(x.get("note", "")) for x in existing.get("highRvolWatch", []) if isinstance(x, dict)}
    for x in out.get("highRvolWatch", []):
        prev = old_rv.get(str(x.get("symbol", "")), "")
        if not _is_placeholder(prev):
            x["note"] = prev
    if not out.get("avoidWarnings") and existing.get("avoidWarnings"):
        out["avoidWarnings"] = _clean_avoid_warnings(existing.get("avoidWarnings"))
    old_diff = str((existing.get("conclusion") or {}).get("diffFromPrevDay", ""))
    if not _is_placeholder(old_diff):
        out.setdefault("conclusion", {})["diffFromPrevDay"] = old_diff
    return out


def _short_http_error(exc: urllib.error.HTTPError) -> tuple[str, str]:
    body = (exc.read() if exc.fp else b"").decode("utf-8", errors="ignore")[:300]
    short = f"HTTP {exc.code}"
    try:
        err_msg = str((json.loads(body).get("error") or {}).get("message") or "").strip()
        if err_msg:
            short = f"HTTP {exc.code}: {err_msg[:90]}"
    except (ValueError, AttributeError):
        pass
    return short, body


def enrich_daily_draft_with_llm(
    draft: dict[str, Any],
    prev_doc: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Enrich narrative fields via Gemini/OpenAI if configured; always validate against 9 redlines."""
    _set_last_llm_error("")
    gemini_key = get_secret("USSTOCK_GEMINI_API_KEY")
    llm_key = get_secret("USSTOCK_LLM_API_KEY")
    if not gemini_key and not llm_key:
        _set_last_llm_error("未配置 Gemini/LLM API Key")
        return draft, False

    prompt = _build_prompt(draft, prev_doc)
    raw_text = ""
    try:
        if gemini_key:
            model = get_secret("USSTOCK_LLM_MODEL") or _DEFAULT_GEMINI_MODEL
            raw_text = _call_gemini(prompt, gemini_key, model)
        else:
            base = get_secret("USSTOCK_LLM_BASE_URL") or _DEFAULT_OPENAI_BASE
            model = get_secret("USSTOCK_LLM_MODEL") or _DEFAULT_OPENAI_MODEL
            raw_text = _call_openai_compat(prompt, llm_key, base, model)
    except urllib.error.HTTPError as exc:
        short, body = _short_http_error(exc)
        _set_last_llm_error(short)
        _LOG.warning("LLM HTTP error %s: %s", exc.code, body)
        return draft, False
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
        _set_last_llm_error(f"{type(exc).__name__}: {str(exc)[:100]}")
        _LOG.warning("LLM request failed (%s): %s", type(exc).__name__, exc)
        return draft, False

    parsed = _extract_json_block(raw_text)
    if not parsed:
        _set_last_llm_error("模型返回非 JSON")
        _LOG.warning("LLM returned non-JSON response (len=%d)", len(raw_text))
        return draft, False

    enriched = _apply_narrative(draft, parsed)
    errs = validate_review_dict(enriched)
    if errs:
        _set_last_llm_error(f"红线校验未通过: {errs[0][:80]}")
        _LOG.warning("LLM enriched draft failed SSOT validation: %s", errs[:3])
        return draft, False
    return enriched, True


def generate_enriched_daily_review(*, use_cache: bool = True, save: bool = True) -> tuple[dict[str, Any], bool]:
    """Build daily draft, enrich narrative via configured LLM if available, and optionally save SSOT JSON."""
    draft = build_daily_draft(use_cache=use_cache, save=False)
    as_of = str(draft["date"])
    prev_dates = [d for d in list_json_dates(DAILY_DIR) if d < as_of]
    prev_doc = read_json(DAILY_DIR / f"{prev_dates[0]}.json") if prev_dates else None
    final_doc, llm_ok = enrich_daily_draft_with_llm(draft, prev_doc)
    if not llm_ok:
        existing = read_json(DAILY_DIR / f"{as_of}.json")
        preserved = _preserve_existing_narrative(final_doc, existing)
        if not validate_review_dict(preserved):
            final_doc = preserved
    if save:
        atomic_write_json(DAILY_DIR / f"{as_of}.json", final_doc)
        export_tos_watchlist(
            [p["symbol"] for p in final_doc.get("positionActions", [])],
            [f["symbol"] for f in final_doc.get("focusList", [])],
        )
    return final_doc, llm_ok
