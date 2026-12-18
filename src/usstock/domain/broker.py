"""Broker execution abstraction: Manual ToS workbench + Schwab/IBKR API extension stubs."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class BrokerOrderRequest:
    """Normalized 1st-Triggers-OCO swing order payload."""

    symbol: str
    shares: int
    order_mode: str  # BREAKOUT_STP_LMT | PULLBACK_LIMIT
    entry_trigger: float
    limit_cap: float
    stop_price: float
    lock_target_price: float
    lock_shares: int


@dataclass(frozen=True)
class BrokerOrderResult:
    """Execution response returned by a broker adapter."""

    ok: bool
    provider: str
    mode: str  # MANUAL_CLIPBOARD | LIVE_API | STUB
    message: str
    order_id: str | None = None
    clipboard: dict[str, str] = field(default_factory=dict)


class BrokerAdapter(Protocol):
    """Protocol for brokerage adapters (thinkorswim manual, Charles Schwab API, IBKR Client Portal)."""

    provider_id: str
    display_name: str
    is_live_api: bool

    def status(self) -> dict[str, Any]:
        """Return adapter readiness and configuration status."""
        ...

    def submit_oco_order(self, req: BrokerOrderRequest) -> BrokerOrderResult:
        """Submit or prepare a 1st-Triggers-OCO bracket order."""
        ...

    def sync_positions(self) -> list[dict[str, Any]]:
        """Fetch live positions from broker (manual adapter returns empty list)."""
        ...


class ManualToSBroker:
    """Default zero-API-risk adapter: formats thinkorswim 1st-Triggers-OCO clipboard strings."""

    provider_id = "manual_tos"
    display_name = "thinkorswim 半自动作战台"
    is_live_api = False

    def status(self) -> dict[str, Any]:
        return {
            "provider": self.provider_id,
            "displayName": self.display_name,
            "isLiveApi": False,
            "ready": True,
            "note": "半自动模式：一键复制 ToS OCO 下单串，成交后点击确认写入持仓（零券商 API 误下单风险）。",
        }

    def submit_oco_order(self, req: BrokerOrderRequest) -> BrokerOrderResult:
        primary = (
            f"BUY +{req.shares} {req.symbol} @{req.entry_trigger:.2f} LMT GTC"
            if req.order_mode == "PULLBACK_LIMIT"
            else f"BUY +{req.shares} {req.symbol} @{req.limit_cap:.2f} STP {req.entry_trigger:.2f} GTC"
        )
        stop_leg = f"SELL -{req.shares} {req.symbol} @{req.stop_price:.2f} STP GTC"
        lock_leg = (
            f"SELL -{req.lock_shares} {req.symbol} @{req.lock_target_price:.2f} LMT GTC"
            if req.lock_shares > 0
            else f"ALERT {req.symbol} >= ${req.lock_target_price:.2f} -> 移止损至保本"
        )
        return BrokerOrderResult(
            ok=True,
            provider=self.provider_id,
            mode="MANUAL_CLIPBOARD",
            message="已生成 ToS 1st-Triggers-OCO 指令，请复制到 thinkorswim 下单。",
            clipboard={"primary": primary, "stop": stop_leg, "lock": lock_leg},
        )

    def sync_positions(self) -> list[dict[str, Any]]:
        return []


class SchwabBrokerStub:
    """Reserved Charles Schwab Trader API adapter (OAuth2 + Account/Order endpoints)."""

    provider_id = "schwab"
    display_name = "Charles Schwab API (预留)"
    is_live_api = True

    def status(self) -> dict[str, Any]:
        has_key = bool((os.environ.get("SCHWAB_APP_KEY") or "").strip())
        has_secret = bool((os.environ.get("SCHWAB_APP_SECRET") or "").strip())
        return {
            "provider": self.provider_id,
            "displayName": self.display_name,
            "isLiveApi": True,
            "ready": False,
            "configured": has_key and has_secret,
            "note": "预留接口：配置 SCHWAB_APP_KEY / SCHWAB_APP_SECRET 与 OAuth2 Refresh Token 后可接入实盘同步与发单。",
        }

    def submit_oco_order(self, req: BrokerOrderRequest) -> BrokerOrderResult:
        raise NotImplementedError("Schwab Trader API 发单尚未启用，请使用 manual_tos 或完成 OAuth2 对接。")

    def sync_positions(self) -> list[dict[str, Any]]:
        raise NotImplementedError("Schwab Trader API 持仓同步尚未启用。")


class IBKRBrokerStub:
    """Reserved Interactive Brokers Client Portal / TWS API adapter."""

    provider_id = "ibkr"
    display_name = "Interactive Brokers API (预留)"
    is_live_api = True

    def status(self) -> dict[str, Any]:
        gw = (os.environ.get("IBKR_GATEWAY_URL") or "").strip()
        return {
            "provider": self.provider_id,
            "displayName": self.display_name,
            "isLiveApi": True,
            "ready": False,
            "configured": bool(gw),
            "note": "预留接口：配置 IBKR_GATEWAY_URL / IBKR_ACCOUNT_ID 后可接入 Client Portal Bracket Order。",
        }

    def submit_oco_order(self, req: BrokerOrderRequest) -> BrokerOrderResult:
        raise NotImplementedError("IBKR Client Portal 发单尚未启用，请使用 manual_tos 或完成网关对接。")

    def sync_positions(self) -> list[dict[str, Any]]:
        raise NotImplementedError("IBKR Client Portal 持仓同步尚未启用。")


_BROKERS: dict[str, BrokerAdapter] = {
    "manual_tos": ManualToSBroker(),
    "schwab": SchwabBrokerStub(),
    "ibkr": IBKRBrokerStub(),
}


def get_active_broker(provider: str | None = None) -> BrokerAdapter:
    """Return configured broker adapter (defaults to safe manual_tos)."""
    key = (provider or os.environ.get("USSTOCK_BROKER_PROVIDER") or "manual_tos").strip().lower()
    return _BROKERS.get(key, _BROKERS["manual_tos"])


def list_broker_adapters() -> list[dict[str, Any]]:
    """Return status metadata for all registered broker adapters."""
    active_id = get_active_broker().provider_id
    out: list[dict[str, Any]] = []
    for key, adapter in _BROKERS.items():
        info = adapter.status()
        info["active"] = key == active_id
        out.append(info)
    return out
