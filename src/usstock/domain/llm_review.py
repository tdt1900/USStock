"""Headless LLM daily review enricher (Gemini REST / OpenAI-compatible, pure stdlib, redline-guarded)."""

from __future__ import annotations

import copy
import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any

from usstock.core.io import DAILY_DIR, atomic_write_json, list_json_dates, read_json
from usstock.core.secrets_store import get_secret
from usstock.domain.regime import build_daily_draft
from usstock.domain.review import validate_review_dict

_LOG = logging.getLogger(__name__)
_DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
_DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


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
        "prevSummary": ((prev_doc or {}).get("conclusion") or {}).get("summary", ""),
    }
    return (
        "你是美股护城河高弹性波段复盘助手。基于以下收盘量化草稿，只返回严格 JSON（不要 Markdown 说明），"
        "字段如下：\n"
        '{"mainlineCatalysts": {"主线名": "简短催化/资金逻辑"}, '
        '"focusCatalysts": {"代码": "简短技术/催化点评"}, '
        '"avoidWarnings": [{"symbol": "代码", "reason": "避坑提示"}], '
        '"summary": "一句话收盘总评（严禁编造数字，不违背大盘红绿灯与Open Heat阀门）", '
        '"diffFromPrevDay": "对比上一交易日的变化"}\n'
        f"数据：\n{json.dumps(compact, ensure_ascii=False)}"
    )


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    cands = data.get("candidates") or []
    if not cands:
        return ""
    parts = ((cands[0].get("content") or {}).get("parts")) or []
    return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))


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

    avoids = payload.get("avoidWarnings")
    if isinstance(avoids, list):
        cleaned = [
            {"symbol": str(a.get("symbol", "")).upper().strip(), "reason": str(a.get("reason", "")).strip()}
            for a in avoids
            if isinstance(a, dict) and str(a.get("symbol", "")).strip() and str(a.get("reason", "")).strip()
        ]
        if cleaned:
            out["avoidWarnings"] = cleaned[:4]

    conc = out.setdefault("conclusion", {})
    if str(payload.get("summary") or "").strip():
        conc["summary"] = str(payload["summary"]).strip()
    if str(payload.get("diffFromPrevDay") or "").strip():
        conc["diffFromPrevDay"] = str(payload["diffFromPrevDay"]).strip()
    return out


def enrich_daily_draft_with_llm(
    draft: dict[str, Any],
    prev_doc: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Enrich narrative fields via Gemini/OpenAI if configured; always validate against 9 redlines."""
    gemini_key = get_secret("USSTOCK_GEMINI_API_KEY")
    llm_key = get_secret("USSTOCK_LLM_API_KEY")
    if not gemini_key and not llm_key:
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
        body = exc.read().decode("utf-8", errors="ignore")[:300]
        _LOG.warning("LLM HTTP error %s: %s", exc.code, body)
        return draft, False
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError) as exc:
        _LOG.warning("LLM request failed (%s): %s", type(exc).__name__, exc)
        return draft, False

    parsed = _extract_json_block(raw_text)
    if not parsed:
        _LOG.warning("LLM returned non-JSON response (len=%d)", len(raw_text))
        return draft, False

    enriched = _apply_narrative(draft, parsed)
    errs = validate_review_dict(enriched)
    if errs:
        _LOG.warning("LLM enriched draft failed SSOT validation: %s", errs[:3])
        return draft, False
    return enriched, True


def generate_enriched_daily_review(*, use_cache: bool = True, save: bool = True) -> tuple[dict[str, Any], bool]:
    """Build daily draft, enrich narrative via configured LLM if available, and optionally save SSOT JSON."""
    draft = build_daily_draft(use_cache=use_cache, save=False)
    as_of = str(draft["date"])
    prev_dates = [d for d in list_json_dates(DAILY_DIR) if d != as_of]
    prev_doc = read_json(DAILY_DIR / f"{prev_dates[0]}.json") if prev_dates else None
    final_doc, llm_ok = enrich_daily_draft_with_llm(draft, prev_doc)
    if save:
        atomic_write_json(DAILY_DIR / f"{as_of}.json", final_doc)
    return final_doc, llm_ok
