"""Feishu custom-bot webhook notifier with HMAC-SHA256 signing (adapted from fuppan, pure stdlib)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from typing import Any

from usstock.core.secrets_store import get_secret


def feishu_sign(secret: str, timestamp: int | None = None) -> tuple[str, str]:
    """Compute Feishu custom-bot HMAC-SHA256 (timestamp, sign)."""
    ts = str(int(time.time()) if timestamp is None else timestamp)
    digest = hmac.new(f"{ts}\n{secret}".encode(), digestmod=hashlib.sha256).digest()
    return ts, base64.b64encode(digest).decode()


def _text_to_post_rows(text: str) -> list[list[dict[str, Any]]]:
    rows: list[list[dict[str, Any]]] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        row: dict[str, Any] = {"tag": "text", "text": line.rstrip()}
        if any(tok in s for tok in ("⚠️", "🔴", "止损", "破位", "锁仓", "+2.0R")):
            row["style"] = ["bold"]
        rows.append([row])
    return rows or [[{"tag": "text", "text": text or "—"}]]


def send_webhook(title: str, text: str, *, url: str | None = None, secret: str | None = None) -> bool:
    """Send Feishu custom-bot rich-text notification."""
    hook_url = (url if url is not None else get_secret("USSTOCK_WEBHOOK_URL")).strip()
    hook_sec = (secret if secret is not None else get_secret("USSTOCK_WEBHOOK_SECRET")).strip()
    if not hook_url:
        return False

    payload: dict[str, Any] = {
        "msg_type": "post",
        "content": {"post": {"zh_cn": {"title": title, "content": _text_to_post_rows(text)}}},
    }
    if hook_sec:
        ts, sign = feishu_sign(hook_sec)
        payload["timestamp"] = ts
        payload["sign"] = sign

    try:
        req = urllib.request.Request(
            hook_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode(errors="ignore").strip()
            if raw.startswith("{"):
                body = json.loads(raw)
                return body.get("code", 0) == 0 and body.get("StatusCode", 0) == 0
            return True
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False
