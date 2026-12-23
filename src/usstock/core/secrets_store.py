"""Web-editable runtime secrets store (data/secrets.json, 0600), adapted from fuppan.

Priority: non-empty value in data/secrets.json > process environment variable.
Boot-time hard secrets (USSTOCK_PORTAL_TOKEN, USSTOCK_SESSION_SECRET) are read-only from env.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from usstock.core.io import DATA_DIR, atomic_write_json, file_lock

DEFAULT_SECRETS_PATH = DATA_DIR / "secrets.json"

EDITABLE_SECRET_KEYS: tuple[str, ...] = (
    "USSTOCK_WEBHOOK_URL",
    "USSTOCK_WEBHOOK_SECRET",
    "USSTOCK_FINNHUB_API_KEY",
    "USSTOCK_GEMINI_API_KEY",
    "USSTOCK_LLM_API_KEY",
    "USSTOCK_LLM_BASE_URL",
    "USSTOCK_LLM_MODEL",
)

READONLY_SECRET_KEYS: tuple[str, ...] = (
    "USSTOCK_PORTAL_TOKEN",
    "USSTOCK_SESSION_SECRET",
    "USSTOCK_PORTAL_URL",
)

SECRET_LABELS: dict[str, str] = {
    "USSTOCK_WEBHOOK_URL": "飞书 Webhook URL（盘前/风控告警）",
    "USSTOCK_WEBHOOK_SECRET": "飞书 Webhook Secret（签名校验，可选）",
    "USSTOCK_FINNHUB_API_KEY": "Finnhub API Key（可选：财报日历与行情备用源）",
    "USSTOCK_GEMINI_API_KEY": "Gemini API Key（无头盘后复盘）",
    "USSTOCK_LLM_API_KEY": "OpenAI 兼容 API Key（预留）",
    "USSTOCK_LLM_BASE_URL": "LLM Base URL（预留）",
    "USSTOCK_LLM_MODEL": "LLM 模型名（可选，默认 gemini-3.5-flash-lite）",
    "USSTOCK_PORTAL_TOKEN": "Portal 登录口令（服务端只读托管）",
    "USSTOCK_SESSION_SECRET": "Session 签名密钥（服务端只读托管）",
    "USSTOCK_PORTAL_URL": "Portal 访问地址（服务端只读托管）",
}


def _resolve_path(path: Path | None = None) -> Path:
    return path or DEFAULT_SECRETS_PATH


def _load_raw(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        k: v
        for k, v in data.items()
        if isinstance(k, str) and isinstance(v, str) and k in EDITABLE_SECRET_KEYS
    }


def get_secret(key: str, *, path: Path | None = None) -> str:
    """Return non-empty secret value: secrets.json wins over env for editable keys."""
    if key in READONLY_SECRET_KEYS:
        return (os.environ.get(key) or "").strip()
    stored = _load_raw(_resolve_path(path)).get(key, "").strip()
    if stored:
        return stored
    return (os.environ.get(key) or "").strip()


def mask_secret(val: str) -> str:
    s = val.strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def list_settings_view(*, path: Path | None = None) -> list[dict[str, Any]]:
    """Return safe masked view of all editable and readonly keys for Portal /settings."""
    p = _resolve_path(path)
    stored = _load_raw(p)
    rows: list[dict[str, Any]] = []
    for k in EDITABLE_SECRET_KEYS:
        s_val = stored.get(k, "").strip()
        e_val = (os.environ.get(k) or "").strip()
        effective = s_val or e_val
        source = "在线配置" if s_val else ("服务端环境" if e_val else "未配置")
        rows.append(
            {
                "key": k,
                "label": SECRET_LABELS.get(k, k),
                "editable": True,
                "configured": bool(effective),
                "masked": mask_secret(effective),
                "source": source,
            }
        )
    for k in READONLY_SECRET_KEYS:
        e_val = (os.environ.get(k) or "").strip()
        rows.append(
            {
                "key": k,
                "label": SECRET_LABELS.get(k, k),
                "editable": False,
                "configured": bool(e_val),
                "masked": mask_secret(e_val) if "TOKEN" in k or "SECRET" in k else e_val,
                "source": "服务端托管" if e_val else "未配置",
            }
        )
    return rows


def update_secrets(updates: dict[str, str], *, path: Path | None = None) -> dict[str, str]:
    """Persist editable secrets into data/secrets.json with 0600 permissions.

    Empty string leaves existing value unchanged unless key is explicitly cleared via `__CLEAR__`.
    """
    p = _resolve_path(path)
    lock_path = p.with_suffix(".lock")
    with file_lock(lock_path):
        current = _load_raw(p)
        for k, raw_v in updates.items():
            if k not in EDITABLE_SECRET_KEYS:
                continue
            val = (raw_v or "").strip()
            if val == "__CLEAR__":
                current.pop(k, None)
            elif val:
                current[k] = val
        atomic_write_json(p, current)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        return current
