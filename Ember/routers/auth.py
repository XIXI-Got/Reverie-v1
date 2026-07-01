"""Dashboard auth endpoints served by api.py.

Mirrors the legacy /auth/* routes on server.py but lives under /api/auth/* so
the REST API is a self-sufficient single HTTPS entrypoint for both the web
dashboard (cookie) and the mobile app (Bearer token).

Login / setup / change-password responses include the session token in the body
so cross-origin mobile clients (where SameSite cookies are blocked) can store it
and send it back via `Authorization: Bearer <token>`.
"""

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

import dashboard_auth
from env_config import get_env
from routers.deps import config, logger

router = APIRouter()


def _set_session_cookie(resp: JSONResponse, token: str) -> None:
    kw = dashboard_auth.session_cookie_kwargs()
    resp.set_cookie(
        kw["key"],
        token,
        httponly=kw["httponly"],
        samesite=kw["samesite"],
        max_age=kw["max_age"],
    )


@router.get("/api/auth/status")
async def auth_status(request: Request):
    """Return auth state (authenticated, setup_needed)."""
    return JSONResponse({
        "authenticated": dashboard_auth.is_authenticated(request, config),
        "setup_needed": dashboard_auth.is_setup_needed(config),
    })


@router.post("/api/auth/setup")
async def auth_setup(payload: dict = Body(default={})):
    """Initial password setup (only when no password is configured)."""
    if not dashboard_auth.is_setup_needed(config):
        return JSONResponse({"error": "Already configured"}, status_code=400)
    password = str(payload.get("password", "")).strip()
    if len(password) < 6:
        return JSONResponse({"error": "密码不能少于6位"}, status_code=400)
    dashboard_auth.save_password_hash(password, config)
    token = dashboard_auth.create_session(config)
    resp = JSONResponse({"ok": True, "token": token})
    _set_session_cookie(resp, token)
    return resp


@router.post("/api/auth/login")
async def auth_login(payload: dict = Body(default={})):
    """Login with password. Returns token for header-based (mobile) clients."""
    password = str(payload.get("password", ""))
    if dashboard_auth.verify_any_password(password, config):
        token = dashboard_auth.create_session(config)
        resp = JSONResponse({"ok": True, "token": token})
        _set_session_cookie(resp, token)
        return resp
    return JSONResponse({"error": "密码错误"}, status_code=401)


@router.post("/api/auth/logout")
async def auth_logout(request: Request):
    """Invalidate the current session token."""
    dashboard_auth.invalidate_session(dashboard_auth.extract_token(request), config)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(dashboard_auth.SESSION_COOKIE)
    return resp


@router.post("/api/auth/change-password")
async def auth_change_password(request: Request, payload: dict = Body(default={})):
    """Change dashboard password (requires current password)."""
    if not dashboard_auth.is_authenticated(request, config):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    if get_env("REVERIE_DASHBOARD_PASSWORD"):
        return JSONResponse(
            {"error": "当前使用环境变量密码，请直接修改 REVERIE_DASHBOARD_PASSWORD"},
            status_code=400,
        )
    current = str(payload.get("current", ""))
    new_pwd = str(payload.get("new", "")).strip()
    if not dashboard_auth.verify_any_password(current, config):
        return JSONResponse({"error": "当前密码错误"}, status_code=401)
    if len(new_pwd) < 6:
        return JSONResponse({"error": "新密码不能少于6位"}, status_code=400)
    dashboard_auth.save_password_hash(new_pwd, config)
    dashboard_auth.clear_all_sessions(config)
    token = dashboard_auth.create_session(config)
    resp = JSONResponse({"ok": True, "token": token})
    _set_session_cookie(resp, token)
    logger.info("Dashboard password changed via api.py")
    return resp
