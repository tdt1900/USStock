"""Portal authentication: signed HttpOnly session cookies, login rate limiting, Same-Origin CSRF check."""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
import urllib.parse

from fastapi import Request
from fastapi.responses import HTMLResponse, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from usstock.portal import templating, ui_tokens

SESSION_COOKIE = "usstock_session"
SESSION_MAX_AGE = 30 * 86400
_SESSION_SALT = "usstock-portal-session-v1"
_TRUSTED_PROXIES = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})

_LOGIN_FAIL_WINDOW_SEC = 60.0
_LOGIN_FAIL_MAX = 5
_RATE_LOCK = threading.Lock()
_LOGIN_FAILS: dict[str, list[float]] = {}


def expected_token() -> str:
    return (os.environ.get("USSTOCK_PORTAL_TOKEN") or "").strip()


def _session_secret(token: str) -> str:
    custom = (os.environ.get("USSTOCK_SESSION_SECRET") or "").strip()
    return custom or hashlib.sha256(f"usstock-secret:{token}".encode()).hexdigest()


def sign_session(token: str) -> str:
    return URLSafeTimedSerializer(_session_secret(token), salt=_SESSION_SALT).dumps({"v": 1})


def verify_session(cookie_value: str, token: str, *, max_age: int = SESSION_MAX_AGE) -> bool:
    if not cookie_value or not token:
        return False
    try:
        data = URLSafeTimedSerializer(_session_secret(token), salt=_SESSION_SALT).loads(cookie_value, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return False
    return isinstance(data, dict) and data.get("v") == 1


def verify_token_value(candidate: str, expected: str) -> bool:
    return bool(candidate and expected) and hmac.compare_digest(candidate.strip(), expected)


def client_ip_of(request: Request) -> str:
    direct = request.client.host if request.client else "unknown"
    if direct in _TRUSTED_PROXIES:
        fwd = (request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if fwd:
            return fwd
    return direct


def check_login_rate_limit(client_ip: str) -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        stamps = [t for t in _LOGIN_FAILS.get(client_ip, ()) if now - t < _LOGIN_FAIL_WINDOW_SEC]
        if stamps:
            _LOGIN_FAILS[client_ip] = stamps
        else:
            _LOGIN_FAILS.pop(client_ip, None)
        return len(stamps) < _LOGIN_FAIL_MAX


def record_login_failure(client_ip: str) -> None:
    now = time.monotonic()
    with _RATE_LOCK:
        stamps = [t for t in _LOGIN_FAILS.get(client_ip, ()) if now - t < _LOGIN_FAIL_WINDOW_SEC]
        stamps.append(now)
        _LOGIN_FAILS[client_ip] = stamps


def clear_login_failures(client_ip: str) -> None:
    with _RATE_LOCK:
        _LOGIN_FAILS.pop(client_ip, None)


def reset_rate_limits() -> None:
    with _RATE_LOCK:
        _LOGIN_FAILS.clear()


def verify_same_origin(request: Request) -> bool:
    host = (request.headers.get("host") or "").strip().lower()
    if not host:
        return True
    has_origin_or_ref = False
    for hdr in ("origin", "referer"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            has_origin_or_ref = True
            parsed = urllib.parse.urlsplit(val)
            if parsed.netloc and parsed.netloc.lower() != host:
                return False
    # Reject cookie-authenticated browser POSTs that strip both Origin and Referer
    if not has_origin_or_ref and request.cookies.get(SESSION_COOKIE):
        auth_hdr = (request.headers.get("authorization") or "").strip()
        if not auth_hdr and not request.headers.get("x-portal-token"):
            return False
    return True


def safe_next_url(raw: str | None) -> str:
    val = (raw or "").strip()
    if not val or "\r" in val or "\n" in val or "\\" in val or not val.startswith("/") or val.startswith("//"):
        return "/"
    return val


def is_https_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    return (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower() == "https"


def is_authenticated(request: Request, token: str) -> bool:
    if not token:
        return True
    if verify_session(request.cookies.get(SESSION_COOKIE, ""), token):
        return True
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer ") and verify_token_value(auth_hdr[7:], token):
        return True
    hdr_token = request.headers.get("x-portal-token", "")
    return bool(hdr_token and verify_token_value(hdr_token, token))


def set_session_cookie(response: Response, token: str, request: Request) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=sign_session(token),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=is_https_request(request),
        path="/",
    )


def render_login_page(*, next_url: str = "/", error: str = "", status_code: int = 200) -> HTMLResponse:
    html = templating.render(
        "portal/login.html",
        root_css=ui_tokens.ROOT_CSS,
        next_url=safe_next_url(next_url),
        error=error,
    )
    return HTMLResponse(html, status_code=status_code)
