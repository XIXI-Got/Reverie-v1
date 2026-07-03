"""Dashboard auth endpoints served by api.py.

Mirrors the legacy /auth/* routes on server.py but lives under /api/auth/* so
the REST API is a self-sufficient single HTTPS entrypoint for both the web
dashboard (cookie) and the mobile app (Bearer token).

Login / setup / change-password responses include the session token in the body
so cross-origin mobile clients (where SameSite cookies are blocked) can store it
and send it back via `Authorization: Bearer <token>`.
"""

import time
from collections import defaultdict

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

import dashboard_auth
from env_config import get_env
from routers.deps import _err, _ok, config, logger

router = APIRouter()

_LOGIN_FAIL_COUNTS: dict[str, int] = defaultdict(int)
_LOGIN_LOCK_UNTIL: dict[str, float] = {}
_LOGIN_MAX_FAILURES = 5
_LOGIN_LOCK_SECONDS = 60


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _login_locked(ip: str) -> bool:
    return time.time() < _LOGIN_LOCK_UNTIL.get(ip, 0)


def _record_login_failure(ip: str) -> None:
    _LOGIN_FAIL_COUNTS[ip] += 1
    if _LOGIN_FAIL_COUNTS[ip] >= _LOGIN_MAX_FAILURES:
        _LOGIN_LOCK_UNTIL[ip] = time.time() + _LOGIN_LOCK_SECONDS
        _LOGIN_FAIL_COUNTS[ip] = 0


def _clear_login_failures(ip: str) -> None:
    _LOGIN_FAIL_COUNTS.pop(ip, None)
    _LOGIN_LOCK_UNTIL.pop(ip, None)


def _set_session_cookie(resp: JSONResponse, token: str, request: Request | None = None) -> None:
    kw = dashboard_auth.session_cookie_kwargs(config, request)
    resp.set_cookie(
        kw["key"],
        token,
        httponly=kw["httponly"],
        samesite=kw["samesite"],
        max_age=kw["max_age"],
        secure=kw.get("secure", False),
    )


@router.get("/api/auth/status")
async def auth_status(request: Request):
    """Return auth state (authenticated, setup_needed)."""
    return JSONResponse(_ok({
        "authenticated": dashboard_auth.is_authenticated(request, config),
        "setup_needed": dashboard_auth.is_setup_needed(config),
    }))


@router.post("/api/auth/setup")
async def auth_setup(request: Request, payload: dict = Body(default={})):
    """Initial password setup (only when no password is configured)."""
    if not dashboard_auth.is_setup_needed(config):
        return _err("Already configured", 400)
    password = str(payload.get("password", "")).strip()
    if len(password) < 6:
        return _err("密码不能少于6位", 400)
    dashboard_auth.save_password_hash(password, config)
    token = dashboard_auth.create_session(config)
    resp = JSONResponse(_ok({"ok": True, "token": token}))
    _set_session_cookie(resp, token, request)
    return resp


@router.post("/api/auth/login")
async def auth_login(request: Request, payload: dict = Body(default={})):
    """Login with password. Returns token for header-based (mobile) clients."""
    ip = _client_ip(request)
    if _login_locked(ip):
        return _err("登录尝试过多，请稍后再试 / Too many attempts, try again later", 429)
    password = str(payload.get("password", ""))
    if dashboard_auth.verify_any_password(password, config):
        _clear_login_failures(ip)
        token = dashboard_auth.create_session(config)
        resp = JSONResponse(_ok({"ok": True, "token": token}))
        _set_session_cookie(resp, token, request)
        return resp
    _record_login_failure(ip)
    return _err("密码错误", 401)


@router.post("/api/auth/logout")
async def auth_logout(request: Request):
    """Invalidate the current session token."""
    dashboard_auth.invalidate_session(dashboard_auth.extract_token(request), config)
    resp = JSONResponse(_ok({"ok": True}))
    resp.delete_cookie(dashboard_auth.SESSION_COOKIE)
    return resp


@router.post("/api/auth/change-password")
async def auth_change_password(request: Request, payload: dict = Body(default={})):
    """Change dashboard password (requires current password)."""
    if not dashboard_auth.is_authenticated(request, config):
        return _err("Unauthorized", 401)
    if get_env("REVERIE_DASHBOARD_PASSWORD"):
        return _err("当前使用环境变量密码，请直接修改 REVERIE_DASHBOARD_PASSWORD", 400)
    current = str(payload.get("current", ""))
    new_pwd = str(payload.get("new", "")).strip()
    if not dashboard_auth.verify_any_password(current, config):
        return _err("当前密码错误", 401)
    if len(new_pwd) < 6:
        return _err("新密码不能少于6位", 400)
    dashboard_auth.save_password_hash(new_pwd, config)
    dashboard_auth.clear_all_sessions(config)
    token = dashboard_auth.create_session(config)
    resp = JSONResponse(_ok({"ok": True, "token": token}))
    _set_session_cookie(resp, token, request)
    logger.info("Dashboard password changed via api.py")
    return resp
