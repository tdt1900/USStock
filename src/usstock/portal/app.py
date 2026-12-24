"""FastAPI application factory for USStock Web Portal."""

from __future__ import annotations

import math
import urllib.parse
from datetime import datetime
from typing import Any

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from usstock.core.io import TEMPLATES_DIR
from usstock.core.secrets_store import EDITABLE_SECRET_KEYS, update_secrets
from usstock.domain.battle import mark_pick_filled, mark_pick_skipped
from usstock.domain.journal import append_journal_lot, delete_journal_trade, import_journal_csv_text, reconcile_tos_fills_to_lots
from usstock.domain.positions import move_position_stop, mutate_positions_config, scale_out_position
from usstock.domain.strategies import apply_strategy_profile
from usstock.domain.tos import merge_tos_into_positions, parse_tos_statement_text
from usstock.market.calendar import ny_today_str
from usstock.portal import auth, routes_analytics, routes_api, views

_AUTH_EXEMPT_PATHS = frozenset({"/healthz", "/login", "/logout"})


def _register_auth_routes(app: FastAPI) -> None:
    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        _, dates = views.load_daily_doc()
        return {"status": "ok", "service": "usstock-portal", "dailyCount": len(dates), "latestDaily": dates[0] if dates else None}

    @app.get("/login", response_class=HTMLResponse)
    def login_get(request: Request, next: str = Query(default="/")) -> Response:
        token = auth.expected_token()
        if not token or auth.is_authenticated(request, token):
            return RedirectResponse(auth.safe_next_url(next), status_code=303)
        return auth.render_login_page(next_url=next)

    @app.post("/login")
    def login_post(request: Request, token: str = Form(default=""), next: str = Form(default="/")) -> Response:
        expected = auth.expected_token()
        if not expected:
            return RedirectResponse(auth.safe_next_url(next), status_code=303)
        ip = auth.client_ip_of(request)
        if not auth.check_login_rate_limit(ip):
            return auth.render_login_page(next_url=next, error="失败次数过多，请 60 秒后重试。", status_code=429)
        if auth.verify_token_value(token, expected):
            auth.clear_login_failures(ip)
            resp = RedirectResponse(auth.safe_next_url(next), status_code=303)
            auth.set_session_cookie(resp, expected, request)
            return resp
        auth.record_login_failure(ip)
        return auth.render_login_page(next_url=next, error="访问口令错误，请重试。", status_code=401)

    @app.post("/logout")
    @app.get("/logout")
    def logout() -> Response:
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(auth.SESSION_COOKIE, path="/")
        return resp


def _register_page_routes(app: FastAPI) -> None:
    @app.get("/", response_class=HTMLResponse)
    def home_page() -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/home.html", views.build_home_context(auth_enabled=bool(auth.expected_token()))))

    @app.get("/battle", response_class=HTMLResponse)
    def battle_page(
        date: str | None = Query(default=None),
        strategy: str | None = Query(default=None),
        flash: str = Query(default=""),
    ) -> HTMLResponse:
        return HTMLResponse(
            views.render_page(
                "portal/battle.html",
                views.build_battle_context(date=date, strategy=strategy, auth_enabled=bool(auth.expected_token()), flash=flash),
            )
        )

    @app.get("/daily", response_class=HTMLResponse)
    def daily_page(date: str | None = Query(default=None)) -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/daily.html", views.build_daily_context(date=date, auth_enabled=bool(auth.expected_token()))))

    @app.get("/positions", response_class=HTMLResponse)
    def positions_page(tab: str = Query(default="positions"), flash: str = Query(default="")) -> HTMLResponse:
        return HTMLResponse(
            views.render_page("portal/positions.html", views.build_positions_context(auth_enabled=bool(auth.expected_token()), flash=flash, active_tab=tab))
        )

    @app.get("/premarket", response_class=HTMLResponse)
    def premarket_page(date: str | None = Query(default=None)) -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/premarket.html", views.build_premarket_context(date=date, auth_enabled=bool(auth.expected_token()))))

    @app.get("/weekly", response_class=HTMLResponse)
    def weekly_page(date: str | None = Query(default=None)) -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/weekly.html", views.build_weekly_context(date=date, auth_enabled=bool(auth.expected_token()))))

    @app.get("/universe", response_class=HTMLResponse)
    def universe_page() -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/universe.html", views.build_universe_context(auth_enabled=bool(auth.expected_token()))))

    @app.get("/backtest", response_class=HTMLResponse)
    def backtest_page() -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/backtest.html", views.build_backtest_context(auth_enabled=bool(auth.expected_token()))))

    @app.get("/journal", response_class=HTMLResponse)
    def journal_page(flash: str = Query(default="")) -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/positions.html", views.build_journal_context(auth_enabled=bool(auth.expected_token()), flash=flash)))

    @app.get("/health", response_class=HTMLResponse)
    def health_page() -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/health.html", views.build_health_context(auth_enabled=bool(auth.expected_token()))))

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(flash: str = Query(default="")) -> HTMLResponse:
        return HTMLResponse(views.render_page("portal/settings.html", views.build_settings_context(auth_enabled=bool(auth.expected_token()), flash=flash)))


def _all_finite(*vals: float) -> bool:
    return all(math.isfinite(v) for v in vals)


def _register_position_form_routes(app: FastAPI) -> None:
    @app.post("/positions/config")
    def positions_update_config(
        accountEquity: float = Form(...), defaultRiskPct: float = Form(...),
        maxOpenHeatPct: float = Form(...), maxThemeHeatPct: float = Form(default=1.5),
        maxSinglePosPct: float = Form(...), lockProfitR: float = Form(...),
    ) -> Response:
        if not _all_finite(accountEquity, defaultRiskPct, maxOpenHeatPct, maxThemeHeatPct, maxSinglePosPct, lockProfitR):
            return RedirectResponse(f"/positions?flash={urllib.parse.quote('风控参数无效')}", status_code=303)

        def _mutate(cfg: dict[str, Any]) -> None:
            cfg["updatedAt"] = ny_today_str()
            cfg["accountEquity"] = round(max(100.0, accountEquity), 2)
            cfg["defaultRiskPct"] = round(max(0.1, min(5.0, defaultRiskPct)), 2)
            cfg["maxOpenHeatPct"] = round(max(0.5, min(15.0, maxOpenHeatPct)), 2)
            cfg["maxThemeHeatPct"] = round(max(0.5, min(10.0, maxThemeHeatPct)), 2)
            cfg["maxSinglePosPct"] = round(max(5.0, min(100.0, maxSinglePosPct)), 2)
            cfg["lockProfitR"] = round(max(1.0, min(5.0, lockProfitR)), 2)

        mutate_positions_config(_mutate)
        routes_api.invalidate_eval_cache()
        return RedirectResponse(f"/positions?flash={urllib.parse.quote('风控参数已保存')}", status_code=303)

def _register_position_action_routes(app: FastAPI) -> None:
    @app.post("/positions/strategy")
    def positions_switch_strategy(profile_id: str = Form(...), next_url: str = Form(default="/positions")) -> Response:
        def _mut(cfg: dict[str, Any]) -> dict[str, Any]:
            prof = apply_strategy_profile(cfg, profile_id)
            cfg["updatedAt"] = ny_today_str()
            return prof

        prof = mutate_positions_config(_mut)
        routes_api.invalidate_eval_cache()
        dest = next_url if next_url.startswith("/") and not next_url.startswith("//") else "/positions"
        sep = "&" if "?" in dest else "?"
        msg = f"已切换策略：{prof['name']} ({prof['badge']})"
        return RedirectResponse(f"{dest}{sep}flash={urllib.parse.quote(msg)}", status_code=303)

    @app.post("/positions/stop")
    def positions_update_stop(
        symbol: str = Form(...),
        stopPrice: float = Form(default=0.0),
        mode: str = Form(default="custom"),
    ) -> Response:
        sym = symbol.strip().upper()
        try:
            if mode == "breakeven":
                def _move_be(cfg: dict[str, Any]) -> float:
                    for p in cfg.get("positions") or []:
                        if str(p.get("symbol", "")).upper() == sym:
                            entry = float(p["entryPrice"])
                            p.setdefault("initialStop", float(p["stopPrice"]) if float(p["stopPrice"]) < entry else round(entry * 0.965, 2))
                            p["stopPrice"] = round(entry, 2)
                            p["note"] = "已推保本 Free-Roll"
                            cfg["updatedAt"] = ny_today_str()
                            return round(entry, 2)
                    raise ValueError(f"未找到持仓 {sym}")

                target_stop = mutate_positions_config(_move_be)
                msg = f"🔒 {sym} 已一键推至保本 (${target_stop:.2f})，风险归零！"
            else:
                if not math.isfinite(stopPrice) or stopPrice <= 0:
                    raise ValueError("止损价必须大于 0")
                move_position_stop(sym, stopPrice)
                msg = f"已更新 {sym} 止损至 ${stopPrice:.2f}"
            routes_api.invalidate_eval_cache()
        except Exception as exc:
            msg = f"改止损失败：{exc}"
        return RedirectResponse(f"/positions?flash={urllib.parse.quote(msg)}", status_code=303)

    @app.post("/positions/scale-out")
    def positions_scale_out(
        symbol: str = Form(...),
        sell_shares: float = Form(...),
        exit_price: float = Form(...),
        move_to_be: str = Form(default="1"),
    ) -> Response:
        sym = symbol.strip().upper()
        if not _all_finite(sell_shares, exit_price) or sell_shares <= 0 or exit_price <= 0:
            return RedirectResponse(f"/positions?flash={urllib.parse.quote('减仓参数无效：股数与成交价必须大于 0')}", status_code=303)
        try:
            to_be = move_to_be in ("1", "true", "on", "yes")
            res = scale_out_position(sym, sell_shares, move_stop_to_be=to_be, note="已分批锁利" + (" · 余仓保本" if to_be else ""))
            latest_doc, _ = views.load_daily_doc()
            regime = str(((latest_doc or {}).get("regime") or {}).get("status") or "UNKNOWN")
            append_journal_lot(
                {
                    "trade_id": f"SO-{sym}-{res['entryDate']}",
                    "symbol": sym,
                    "direction": "LONG",
                    "entry_date": res["entryDate"],
                    "exit_date": ny_today_str(),
                    "shares": res["soldShares"],
                    "entry_price": res["entryPrice"],
                    "initial_stop": res["initialStop"],
                    "exit_price": round(exit_price, 2),
                    "setup_type": "分批锁利",
                    "market_regime": regime,
                    "fees": 0.0,
                }
            )
            routes_api.invalidate_eval_cache()
            be_txt = f"，余 {res['remainingShares']} 股止损已推至 ${res['newStop']:.2f}" if (res["remainingShares"] > 0 and res["newStop"]) else "（已全部平仓）"
            msg = f"🎯 已卖出 {res['soldShares']} 股 {sym} @ ${exit_price:.2f} 并自动记账{be_txt}"
        except Exception as exc:
            msg = f"减仓失败：{exc}"
        return RedirectResponse(f"/positions?flash={urllib.parse.quote(msg)}", status_code=303)


def _register_position_crud_routes(app: FastAPI) -> None:
    @app.post("/positions/add")
    def positions_add(
        symbol: str = Form(...), shares: float = Form(...), entryPrice: float = Form(...),
        stopPrice: float = Form(...), note: str = Form(default=""),
    ) -> Response:
        sym = symbol.strip().upper()
        if not sym or not _all_finite(shares, entryPrice, stopPrice) or shares <= 0 or entryPrice <= 0 or stopPrice <= 0:
            return RedirectResponse(f"/positions?flash={urllib.parse.quote('参数无效：股数、成本与止损必须大于 0')}", status_code=303)

        def _mutate(cfg: dict[str, Any]) -> None:
            positions = list(cfg.get("positions") or [])
            today_str = datetime.now().strftime("%Y-%m-%d")
            for p in positions:
                if str(p.get("symbol", "")).upper() == sym:
                    p.update({"shares": shares, "entryPrice": entryPrice, "stopPrice": stopPrice, "note": note.strip()})
                    p.setdefault("initialStop", stopPrice if stopPrice < entryPrice else round(entryPrice * 0.965, 2))
                    p.setdefault("entryDate", today_str)
                    break
            else:
                positions.append(
                    {
                        "symbol": sym,
                        "shares": shares,
                        "entryPrice": entryPrice,
                        "stopPrice": stopPrice,
                        "initialStop": stopPrice if stopPrice < entryPrice else round(entryPrice * 0.965, 2),
                        "entryDate": today_str,
                        "note": note.strip(),
                    }
                )
            cfg["updatedAt"] = today_str
            cfg["positions"] = positions

        mutate_positions_config(_mutate)
        routes_api.invalidate_eval_cache()
        return RedirectResponse(f"/positions?flash={urllib.parse.quote(f'已保存持仓 {sym}')}", status_code=303)

    @app.post("/positions/delete")
    def positions_delete(symbol: str = Form(...)) -> Response:
        sym = symbol.strip().upper()

        def _mutate(cfg: dict[str, Any]) -> None:
            cfg["positions"] = [p for p in (cfg.get("positions") or []) if str(p.get("symbol", "")).upper() != sym]
            cfg["updatedAt"] = datetime.now().strftime("%Y-%m-%d")

        mutate_positions_config(_mutate)
        routes_api.invalidate_eval_cache()
        return RedirectResponse(f"/positions?flash={urllib.parse.quote(f'已移除持仓 {sym}')}", status_code=303)

    @app.post("/positions/import-tos")
    async def positions_import_tos(file: UploadFile = File(...)) -> Response:
        text = (await file.read()).decode("utf-8-sig", errors="replace")
        try:
            parsed = parse_tos_statement_text(text)

            def _mutate(cfg: dict[str, Any]) -> tuple[int, list[str]]:
                merged, warnings = merge_tos_into_positions(cfg, parsed)
                cfg.clear()
                cfg.update(merged)
                return len(merged.get("positions", [])), warnings

            count, warnings = mutate_positions_config(_mutate)
            latest_doc, _ = views.load_daily_doc()
            regime = str(((latest_doc or {}).get("regime") or {}).get("status") or "UNKNOWN")
            journal_added = reconcile_tos_fills_to_lots(parsed.get("trade_fills") or [], market_regime=regime)
            routes_api.invalidate_eval_cache()
            msg = f"已从 ToS CSV 同步 {count} 只持仓"
            if journal_added:
                msg += f"，自动入账 {journal_added} 条已平仓记录"
            if warnings:
                msg += f"（{len(warnings)} 条止损提示）"
        except Exception as exc:
            msg = f"导入失败：{exc}"
        return RedirectResponse(f"/positions?flash={urllib.parse.quote(msg)}", status_code=303)


def _register_journal_and_settings_routes(app: FastAPI) -> None:
    @app.post("/journal/import-csv")
    async def journal_import_csv(file: UploadFile = File(...)) -> Response:
        text = (await file.read()).decode("utf-8-sig", errors="replace")
        try:
            cnt = import_journal_csv_text(text)
            msg = f"已导入 {cnt} 条成交批次记录" if cnt > 0 else "未发现新增成交记录（重复项已自动跳过）"
        except Exception as exc:
            msg = f"导入失败：{exc}"
        return RedirectResponse(f"/positions?tab=journal&flash={urllib.parse.quote(msg)}", status_code=303)

    @app.post("/journal/add")
    def journal_add(
        trade_id: str = Form(...), symbol: str = Form(...), entry_date: str = Form(...), exit_date: str = Form(...),
        shares: float = Form(...), entry_price: float = Form(...), initial_stop: float = Form(...), exit_price: float = Form(...),
        setup_type: str = Form(default="WedgePop"), market_regime: str = Form(default="GREEN"),
    ) -> Response:
        tid, sym = trade_id.strip(), symbol.strip().upper()
        if (
            not tid
            or not sym
            or not _all_finite(shares, entry_price, initial_stop, exit_price)
            or shares <= 0
            or entry_price <= 0
            or initial_stop <= 0
            or exit_price <= 0
            or exit_date < entry_date
        ):
            return RedirectResponse(f"/positions?tab=journal&flash={urllib.parse.quote('记账参数无效：股数与价格必须大于 0 且离场日不得早于入场日')}", status_code=303)
        append_journal_lot(
            {
                "trade_id": tid, "symbol": sym, "direction": "LONG",
                "entry_date": entry_date, "exit_date": exit_date, "shares": shares,
                "entry_price": entry_price, "initial_stop": initial_stop, "exit_price": exit_price,
                "setup_type": setup_type.strip() or "WedgePop", "market_regime": market_regime, "fees": 0.0,
            }
        )
        return RedirectResponse(f"/positions?tab=journal&flash={urllib.parse.quote(f'已记账 {sym}')}", status_code=303)

    @app.post("/journal/delete")
    def journal_delete(trade_id: str = Form(...)) -> Response:
        removed = delete_journal_trade(trade_id)
        msg = f"已删除交易 {trade_id.strip()}（{removed} 条批次）" if removed else "未找到对应交易记录"
        return RedirectResponse(f"/positions?tab=journal&flash={urllib.parse.quote(msg)}", status_code=303)

    @app.post("/settings/save")
    async def settings_save(request: Request) -> Response:
        form = await request.form()
        updates = {k: str(form.get(k, "")) for k in EDITABLE_SECRET_KEYS if k in form}
        update_secrets(updates)
        return RedirectResponse(f"/settings?flash={urllib.parse.quote('设置已安全保存')}", status_code=303)

    @app.post("/battle/fill")
    def battle_fill(
        trade_date: str = Form(...),
        symbol: str = Form(...),
        fill_price: float = Form(...),
        shares: float = Form(...),
        stop_price: float = Form(...),
        note: str = Form(default=""),
        strategy_id: str = Form(default=""),
        view_strategy: str = Form(default="ALL"),
    ) -> Response:
        strat_qs = f"&strategy={urllib.parse.quote(view_strategy)}" if view_strategy else ""
        if not _all_finite(fill_price, shares, stop_price) or fill_price <= 0 or shares <= 0 or stop_price <= 0:
            return RedirectResponse(f"/battle?date={urllib.parse.quote(trade_date)}{strat_qs}&flash={urllib.parse.quote('成交参数无效')}", status_code=303)
        try:
            mark_pick_filled(
                trade_date, symbol, fill_price=fill_price, shares=shares, stop_price=stop_price,
                note=note, strategy_id=strategy_id.strip() or None,
            )
            routes_api.invalidate_eval_cache()
            msg = f"已确认成交 {symbol.strip().upper()} 并写入持仓台账"
        except Exception as exc:
            msg = f"操作失败：{exc}"
        return RedirectResponse(f"/battle?date={urllib.parse.quote(trade_date)}{strat_qs}&flash={urllib.parse.quote(msg)}", status_code=303)

    @app.post("/battle/skip")
    def battle_skip(
        trade_date: str = Form(...),
        symbol: str = Form(...),
        reason: str = Form(default=""),
        strategy_id: str = Form(default=""),
        view_strategy: str = Form(default="ALL"),
    ) -> Response:
        strat_qs = f"&strategy={urllib.parse.quote(view_strategy)}" if view_strategy else ""
        try:
            mark_pick_skipped(trade_date, symbol, reason=reason, strategy_id=strategy_id.strip() or None)
            msg = f"已将 {symbol.strip().upper()} 标记为放弃"
        except Exception as exc:
            msg = f"操作失败：{exc}"
        return RedirectResponse(f"/battle?date={urllib.parse.quote(trade_date)}{strat_qs}&flash={urllib.parse.quote(msg)}", status_code=303)


def create_app() -> FastAPI:
    app = FastAPI(title="USStock Web Portal", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def auth_and_security_middleware(request: Request, call_next: Any) -> Response:
        path = request.url.path
        token = auth.expected_token()
        if token and path not in _AUTH_EXEMPT_PATHS and not auth.is_authenticated(request, token):
            if path.startswith("/api/"):
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            qs = f"?{request.url.query}" if request.url.query else ""
            nxt = urllib.parse.quote(auth.safe_next_url(f"{path}{qs}"), safe="")
            return RedirectResponse(f"/login?next={nxt}", status_code=303)
        if request.method == "POST" and not auth.verify_same_origin(request):
            return JSONResponse({"error": "cross-origin POST rejected"}, status_code=403)
        resp: Response = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.get("/assets/charts.js")
    def charts_js() -> Response:
        js_path = TEMPLATES_DIR / "portal" / "charts.js"
        return Response(js_path.read_text(encoding="utf-8"), media_type="application/javascript", headers={"Cache-Control": "public, max-age=300"})

    _register_auth_routes(app)
    _register_page_routes(app)
    _register_position_form_routes(app)
    _register_position_action_routes(app)
    _register_position_crud_routes(app)
    _register_journal_and_settings_routes(app)
    app.include_router(routes_api.router)
    app.include_router(routes_analytics.router)
    return app
