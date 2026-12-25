"""JSON & interactive action API routes for USStock Web Portal."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, PlainTextResponse

from usstock.core.db import recent_job_runs
from usstock.core.io import BACKTEST_DIR, DATA_DIR, read_json
from usstock.core.notify import send_webhook
from usstock.domain.analytics import load_watchlist
from usstock.domain.battle import generate_battle_plan, load_battle_plan, refresh_battle_live
from usstock.domain.broker import list_broker_adapters
from usstock.domain.deep_dive import analyze_ticker
from usstock.domain.positions import evaluate_portfolio, load_positions_config
from usstock.domain.premarket import run_premarket_scan
from usstock.domain.weekly import run_weekly_scan
from usstock.market.earnings import fetch_earnings_days_map
from usstock.market.quotes import fetch_ohlcv_batch
from usstock.portal import views

router = APIRouter()

_EVAL_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_EVAL_LOCK = threading.Lock()
_SCAN_LOCK = threading.Lock()
_BG_LOCK = threading.Lock()
_BG_TASKS: dict[str, dict[str, Any]] = {}


def _launch_bg_task(name: str, fn: Callable[[], dict[str, Any]]) -> JSONResponse:
    if not _SCAN_LOCK.acquire(blocking=False):
        return JSONResponse({"error": "已有扫描任务正在运行，请稍候重试"}, status_code=409)
    tid = uuid.uuid4().hex[:12]
    with _BG_LOCK:
        _BG_TASKS[tid] = {"id": tid, "name": name, "status": "running", "result": None, "error": None}
        if len(_BG_TASKS) > 40:
            for old_k in list(_BG_TASKS.keys())[:-20]:
                _BG_TASKS.pop(old_k, None)

    def _worker() -> None:
        try:
            res = fn()
            with _BG_LOCK:
                _BG_TASKS[tid].update({"status": "done", "result": res})
        except Exception as exc:
            with _BG_LOCK:
                _BG_TASKS[tid].update({"status": "failed", "error": str(exc)})
        finally:
            _SCAN_LOCK.release()

    threading.Thread(target=_worker, daemon=True).start()
    return JSONResponse({"ok": True, "async": True, "taskId": tid}, status_code=202)


def invalidate_eval_cache() -> None:
    """Clear cached live portfolio evaluation after any position or risk-config mutation."""
    with _EVAL_LOCK:
        _EVAL_CACHE["ts"] = 0.0
        _EVAL_CACHE["data"] = None


@router.get("/api/daily")
def api_daily(date: str | None = Query(default=None)) -> JSONResponse:
    doc, dates = views.load_daily_doc(date)
    if not doc:
        return JSONResponse({"error": "no daily review found", "dates": []}, status_code=404)
    return JSONResponse({"dates": dates, "data": doc})


@router.get("/api/positions")
def api_positions() -> JSONResponse:
    return JSONResponse(load_positions_config())


@router.get("/api/positions/evaluate")
def api_positions_evaluate(force: bool = Query(default=False)) -> JSONResponse:
    now = time.monotonic()
    with _EVAL_LOCK:
        if not force and _EVAL_CACHE["data"] is not None and (now - _EVAL_CACHE["ts"]) < 180.0:
            return JSONResponse(_EVAL_CACHE["data"])
    pos_cfg = load_positions_config()
    pos_syms = [str(p["symbol"]).upper() for p in pos_cfg.get("positions", [])]
    if not pos_syms:
        return JSONResponse({"asOf": "", "summary": {"openHeatPct": 0.0, "positionCount": 0}, "positions": []})
    try:
        ohlcv = fetch_ohlcv_batch(["SPY"] + pos_syms, period="1y", interval="1d", use_cache=not force, cache_tag="daily1y")
        spy_df = ohlcv.get("SPY")
        if spy_df is None or spy_df.empty:
            return JSONResponse({"error": "SPY benchmark unavailable"}, status_code=503)
        latest_doc, _ = views.load_daily_doc()
        regime_status = str(((latest_doc or {}).get("regime") or {}).get("status") or "YELLOW")
        e_map = fetch_earnings_days_map(pos_syms, use_cache=not force)
        report = evaluate_portfolio(pos_cfg, ohlcv, spy_df["Close"], regime_status=regime_status, earnings_days_map=e_map)
        with _EVAL_LOCK:
            _EVAL_CACHE["ts"] = time.monotonic()
            _EVAL_CACHE["data"] = report
        return JSONResponse(report)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@router.get("/api/deep-dive")
def api_deep_dive(
    symbol: str = Query(..., min_length=1, max_length=12),
    entry: float | None = Query(default=None),
    stop: float | None = Query(default=None),
    risk: float | None = Query(default=None),
    equity: float | None = Query(default=None),
    fast: bool = Query(default=False),
    ignore_gates: bool = Query(default=False),
) -> JSONResponse:
    try:
        data = analyze_ticker(
            symbol,
            entry=entry,
            stop=stop,
            risk_pct=risk,
            equity=equity,
            include_intraday=not fast,
            ignore_gates=ignore_gates,
        )
        sym_up = str(data.get("symbol") or symbol).upper()
        data.setdefault("pinned", any(str(w.get("symbol", "")).upper() == sym_up for w in load_watchlist()))
        return JSONResponse(data)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@router.get("/api/tasks/{task_id}")
def api_task_status(task_id: str) -> JSONResponse:
    with _BG_LOCK:
        info = _BG_TASKS.get(task_id)
    if not info:
        return JSONResponse({"error": "task not found"}, status_code=404)
    return JSONResponse(info)


@router.post("/api/premarket/refresh")
def api_premarket_refresh(async_mode: bool = Query(default=False)) -> JSONResponse:
    def _run() -> dict[str, Any]:
        doc = run_premarket_scan(save=True)
        return {"ok": True, "date": doc["date"], "epCount": len(doc.get("epRadar", []))}

    if async_mode:
        return _launch_bg_task("premarket_refresh", _run)
    if not _SCAN_LOCK.acquire(blocking=False):
        return JSONResponse({"error": "已有扫描任务正在运行，请稍候重试"}, status_code=409)
    try:
        return JSONResponse(_run())
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        _SCAN_LOCK.release()


@router.post("/api/weekly/refresh")
def api_weekly_refresh(with_earnings: bool = Query(default=False), async_mode: bool = Query(default=False)) -> JSONResponse:
    def _run() -> dict[str, Any]:
        doc = run_weekly_scan(with_earnings=with_earnings, save=True)
        return {"ok": True, "date": doc["date"]}

    if async_mode:
        return _launch_bg_task("weekly_refresh", _run)
    if not _SCAN_LOCK.acquire(blocking=False):
        return JSONResponse({"error": "已有扫描任务正在运行，请稍候重试"}, status_code=409)
    try:
        return JSONResponse(_run())
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        _SCAN_LOCK.release()


@router.get("/api/battle")
def api_battle(date: str | None = Query(default=None)) -> JSONResponse:
    doc, dates = load_battle_plan(date)
    return JSONResponse({"dates": dates, "data": doc, "brokers": list_broker_adapters()})


@router.post("/api/battle/generate")
def api_battle_generate(check_earnings: bool = Query(default=True), async_mode: bool = Query(default=False)) -> JSONResponse:
    def _run() -> dict[str, Any]:
        doc = generate_battle_plan(use_cache=True, check_earnings=check_earnings, save=True)
        plans = doc.get("plansByStrategy") if isinstance(doc.get("plansByStrategy"), dict) else {}
        total_signals = sum(len(p.get("picks", [])) for p in plans.values() if isinstance(p, dict)) if plans else len(doc.get("picks", []))
        return {"ok": True, "date": doc["date"], "mode": doc["mode"], "picksCount": len(doc.get("picks", [])), "totalSignals": total_signals}

    if async_mode:
        return _launch_bg_task("battle_generate", _run)
    if not _SCAN_LOCK.acquire(blocking=False):
        return JSONResponse({"error": "已有扫描任务正在运行，请稍候重试"}, status_code=409)
    try:
        return JSONResponse(_run())
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        _SCAN_LOCK.release()


@router.post("/api/battle/refresh")
def api_battle_refresh(date: str | None = Query(default=None)) -> JSONResponse:
    try:
        doc, new_alerts = refresh_battle_live(date, save=True)
        return JSONResponse({"ok": True, "date": doc["date"], "refreshedAt": doc.get("refreshedAt"), "newAlerts": new_alerts, "data": doc})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@router.get("/api/brokers")
def api_brokers() -> JSONResponse:
    return JSONResponse({"brokers": list_broker_adapters()})


@router.get("/api/universe")
def api_universe() -> JSONResponse:
    return JSONResponse(read_json(DATA_DIR / "active_top100.json", default={}) or {})


@router.get("/api/backtest")
def api_backtest() -> JSONResponse:
    return JSONResponse(read_json(BACKTEST_DIR / "history.json", default={}) or {})


@router.get("/api/health")
def api_health() -> JSONResponse:
    runs = recent_job_runs(limit=15)
    failed = sum(1 for r in runs[:5] if r.get("status") == "failed")
    return JSONResponse({"overall": "degraded" if failed > 0 else "ok", "recentFailed": failed, "runs": runs})


@router.post("/api/settings/test-webhook")
def api_test_webhook() -> JSONResponse:
    ok = send_webhook("USStock 测试推送", "Web Portal 飞书 Webhook 连通性测试成功 ✅")
    return JSONResponse({"ok": ok}, status_code=200 if ok else 400)


@router.get("/api/tos-watchlist", response_class=PlainTextResponse)
def api_tos_watchlist(date: str | None = Query(default=None)) -> PlainTextResponse:
    doc, _ = views.load_daily_doc(date)
    syms: list[str] = []
    if doc:
        for p in doc.get("positionActions", []):
            s = str(p.get("symbol", "")).upper()
            if s and s not in syms:
                syms.append(s)
        for f in doc.get("focusList", []):
            s = str(f.get("symbol", "")).upper()
            if s and s not in syms:
                syms.append(s)
    return PlainTextResponse(
        "\n".join(syms) + ("\n" if syms else ""),
        headers={"Content-Disposition": 'attachment; filename="tos_watchlist.txt"'},
    )
