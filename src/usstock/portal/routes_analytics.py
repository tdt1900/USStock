"""Analytics, charting, watchlist, market-clock, and pre-trade simulator API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Form, Query
from fastapi.responses import JSONResponse

from usstock.domain.analytics import (
    build_chart_payload,
    build_journal_analytics,
    build_universe_enriched,
    get_market_status,
    load_watchlist,
    simulate_position_impact,
    toggle_watchlist_symbol,
)
from usstock.domain.backtest import run_backtest_eval
from usstock.domain.llm_review import generate_enriched_daily_review, get_last_llm_error
from usstock.portal import routes_api

router = APIRouter()


@router.get("/api/market-status")
def api_market_status() -> JSONResponse:
    return JSONResponse(get_market_status())


@router.get("/api/chart/{symbol}")
def api_chart(symbol: str, bars: int = Query(default=120, ge=30, le=252)) -> JSONResponse:
    try:
        return JSONResponse(build_chart_payload(symbol, bars=bars))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@router.get("/api/watchlist")
def api_watchlist() -> JSONResponse:
    return JSONResponse({"items": load_watchlist()})


@router.post("/api/watchlist/toggle")
def api_watchlist_toggle(symbol: str = Form(...), note: str = Form(default="")) -> JSONResponse:
    try:
        return JSONResponse(toggle_watchlist_symbol(symbol, note=note))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.get("/api/journal/analytics")
def api_journal_analytics() -> JSONResponse:
    return JSONResponse(build_journal_analytics())


@router.get("/api/universe/enriched")
def api_universe_enriched() -> JSONResponse:
    return JSONResponse(build_universe_enriched())


@router.get("/api/positions/simulate")
def api_positions_simulate(
    symbol: str = Query(..., min_length=1, max_length=12),
    entry: float = Query(...),
    stop: float = Query(...),
    risk: float | None = Query(default=None),
) -> JSONResponse:
    try:
        return JSONResponse(simulate_position_impact(symbol, entry=entry, stop=stop, risk_pct=risk))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.post("/api/daily/generate")
def api_daily_generate() -> JSONResponse:
    def _run() -> dict[str, Any]:
        final_doc, llm_ok = generate_enriched_daily_review(use_cache=True, save=True)
        bt = run_backtest_eval(use_cache=True)
        return {
            "ok": True,
            "date": final_doc["date"],
            "regime": final_doc["regime"]["status"],
            "llm": llm_ok,
            "llmError": "" if llm_ok else get_last_llm_error(),
            "btCount": len(bt["records"]),
        }

    return routes_api._launch_bg_task("daily_generate", _run)
