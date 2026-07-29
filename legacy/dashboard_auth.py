# ============================================================
# Shared dashboard session auth (server.py :8000 + api.py :8080)
# Cookie: reverie_session — persisted to buckets_dir for cross-process use
# ============================================================

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

SESSION_COOKIE = "reverie_session"
SESSION_TTL = 86400 * 7  # 7 days


def _buckets_dir(config: dict | None = None) -> str:
    if config and config.get("buckets_dir"):
        return config["buckets_dir"]
    from env_config import get_env
    return get_env("REVERIE_BUCKETS_DIR", "buckets")


def _auth_file(config: dict | None = None) -> str:
    return os.path.join(_buckets_dir(config), ".dashboard_auth.json")


def _sessions_file(config: dict | None = None) -> str:
    return os.path.join(_buckets_dir(config), ".dashboard_sessions.json")


def _load_sessions(config: dict | None = None) -> dict[str, float]:
    path = _sessions_file(config)
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            raw = data.get("sessions") or {}
            now = time.time()
            return {k: float(v) for k, v in raw.items() if float(v) > now}
    except Exception:
        pass
    return {}


def _save_sessions(sessions: dict[str, float], config: dict | None = None) -> None:
    path = _sessions_file(config)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"sessions": sessions}, f)


def load_password_hash(config: dict | None = None) -> str | None:
    try:
        auth_file = _auth_file(config)
        if os.path.exists(auth_file):
            with open(auth_file, "r", encoding="utf-8") as f:
                return json.load(f).get("password_hash")
    except Exception:
        pass
    return None


def save_password_hash(password: str, config: dict | None = None) -> None:
    salt = secrets.token_hex(16)
    h = hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()
    auth_file = _auth_file(config)
    os.makedirs(os.path.dirname(auth_file) or ".", exist_ok=True)
    with open(auth_file, "w", encoding="utf-8") as f:
        json.dump({"password_hash": f"{salt}:{h}"}, f)


def verify_password_hash(password: str, stored: str) -> bool:
    if ":" not in stored:
        return False
    salt, h = stored.split(":", 1)
    return hmac.compare_digest(
        h, hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()
    )


def is_setup_needed(config: dict | None = None) -> bool:
    from env_config import get_env
    if get_env("REVERIE_DASHBOARD_PASSWORD"):
        return False
    return load_password_hash(config) is None


def verify_any_password(password: str, config: dict | None = None) -> bool:
    from env_config import get_env
    env_pwd = get_env("REVERIE_DASHBOARD_PASSWORD")
    if env_pwd:
        return hmac.compare_digest(password, env_pwd)
    stored = load_password_hash(config)
    if not stored:
        return False
    return verify_password_hash(password, stored)


def create_session(config: dict | None = None) -> str:
    token = secrets.token_urlsafe(32)
    sessions = _load_sessions(config)
    sessions[token] = time.time() + SESSION_TTL
    _save_sessions(sessions, config)
    return token


def invalidate_session(token: str | None, config: dict | None = None) -> None:
    if not token:
        return
    sessions = _load_sessions(config)
    sessions.pop(token, None)
    _save_sessions(sessions, config)


def clear_all_sessions(config: dict | None = None) -> None:
    _save_sessions({}, config)


def extract_token(request: Any) -> str | None:
    """Read session token from cookie or `Authorization: Bearer <token>` header.

    Cookie is used by the same-origin web dashboard; the Bearer header is used
    by the mobile app (Capacitor) where cross-site cookies are blocked.
    """
    token = None
    try:
        token = request.cookies.get(SESSION_COOKIE)
    except Exception:
        token = None
    if token:
        return token
    try:
        auth_header = request.headers.get("authorization") or request.headers.get("Authorization")
    except Exception:
        auth_header = None
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip() or None
    return None


def is_authenticated(request: Any, config: dict | None = None) -> bool:
    token = extract_token(request)
    if not token:
        return False
    sessions = _load_sessions(config)
    expiry = sessions.get(token)
    if expiry is None or time.time() > expiry:
        sessions.pop(token, None)
        _save_sessions(sessions, config)
        return False
    return True


def session_cookie_kwargs() -> dict:
    return {
        "key": SESSION_COOKIE,
        "httponly": True,
        "samesite": "lax",
        "max_age": SESSION_TTL,
    }
