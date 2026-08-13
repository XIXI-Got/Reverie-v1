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

from collections import defaultdict

SESSION_COOKIE = "reverie_session"
SESSION_TTL = 86400 * 7  # 7 days
_SESSIONS_CACHE_TTL = 5.0
_sessions_cache: dict[str, tuple[float, dict[str, float]]] = {}

LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 60
_login_fail_counts: dict[str, int] = defaultdict(int)
_login_lock_until: dict[str, float] = {}

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def _buckets_dir(config: dict | None = None) -> str:
    if config and config.get("buckets_dir"):
        return config["buckets_dir"]
    from env_config import get_env
    return get_env("REVERIE_BUCKETS_DIR", "buckets")


def _auth_file(config: dict | None = None) -> str:
    return os.path.join(_buckets_dir(config), ".dashboard_auth.json")


def _sessions_file(config: dict | None = None) -> str:
    return os.path.join(_buckets_dir(config), ".dashboard_sessions.json")


def _invalidate_sessions_cache(config: dict | None = None) -> None:
    _sessions_cache.pop(_sessions_file(config), None)


def _load_sessions(config: dict | None = None) -> dict[str, float]:
    path = _sessions_file(config)
    now = time.time()
    cached = _sessions_cache.get(path)
    if cached and now - cached[0] < _SESSIONS_CACHE_TTL:
        return dict(cached[1])
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            raw = data.get("sessions") or {}
            sessions = {k: float(v) for k, v in raw.items() if float(v) > now}
            _sessions_cache[path] = (now, sessions)
            return dict(sessions)
    except Exception:
        pass
    _sessions_cache[path] = (now, {})
    return {}


def _save_sessions(sessions: dict[str, float], config: dict | None = None) -> None:
    from utils import atomic_json_write

    path = _sessions_file(config)
    atomic_json_write(path, {"sessions": sessions})
    _invalidate_sessions_cache(config)


def _load_auth_record(config: dict | None = None) -> dict | None:
    try:
        auth_file = _auth_file(config)
        if os.path.exists(auth_file):
            with open(auth_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception:
        pass
    return None


def load_password_hash(config: dict | None = None) -> str | None:
    record = _load_auth_record(config)
    if not record:
        return None
    if record.get("algo") == "scrypt":
        salt = record.get("salt")
        h = record.get("password_hash")
        if salt and h:
            return f"{salt}:{h}"
        return None
    return record.get("password_hash")


def _hash_scrypt(password: str, salt_hex: str) -> str:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=bytes.fromhex(salt_hex),
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    ).hex()


def save_password_hash(password: str, config: dict | None = None) -> None:
    salt = secrets.token_hex(16)
    h = _hash_scrypt(password, salt)
    auth_file = _auth_file(config)
    os.makedirs(os.path.dirname(auth_file) or ".", exist_ok=True)
    with open(auth_file, "w", encoding="utf-8") as f:
        json.dump({"password_hash": h, "salt": salt, "algo": "scrypt"}, f)


def _verify_sha256_legacy(password: str, stored: str) -> bool:
    if ":" not in stored:
        return False
    salt, h = stored.split(":", 1)
    return hmac.compare_digest(
        h, hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()
    )


def _verify_scrypt(password: str, record: dict) -> bool:
    salt = record.get("salt")
    h = record.get("password_hash")
    if not salt or not h:
        return False
    try:
        computed = _hash_scrypt(password, salt)
        return hmac.compare_digest(computed, h)
    except Exception:
        return False


def verify_password_hash(password: str, stored: str, config: dict | None = None) -> bool:
    record = _load_auth_record(config)
    if record and record.get("algo") == "scrypt":
        return _verify_scrypt(password, record)
    if _verify_sha256_legacy(password, stored):
        if config is not None:
            save_password_hash(password, config)
        return True
    return False


def is_setup_needed(config: dict | None = None) -> bool:
    from env_config import get_env
    if get_env("REVERIE_DASHBOARD_PASSWORD"):
        return False
    return load_password_hash(config) is None


def verify_any_password(password: str, config: dict | None = None) -> bool:
    from env_config import get_env
    env_pwd = get_env("REVERIE_DASHBOARD_PASSWORD")
    if env_pwd:
        if len(password) != len(env_pwd):
            return False
        return hmac.compare_digest(password, env_pwd)
    stored = load_password_hash(config)
    if not stored:
        return False
    return verify_password_hash(password, stored, config)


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


def _is_https_request(request: Any) -> bool:
    try:
        if getattr(request.url, "scheme", "") == "https":
            return True
    except Exception:
        pass
    try:
        proto = request.headers.get("x-forwarded-proto") or request.headers.get("X-Forwarded-Proto")
        if proto and proto.split(",")[0].strip().lower() == "https":
            return True
    except Exception:
        pass
    return False


def session_cookie_kwargs(config: dict | None = None, request: Any = None) -> dict:
    kwargs: dict[str, Any] = {
        "key": SESSION_COOKIE,
        "httponly": True,
        "samesite": "lax",
        "max_age": SESSION_TTL,
    }
    secure = False
    if config:
        dash = config.get("dashboard") or {}
        if dash.get("secure_cookie"):
            secure = True
    if request is not None and not secure:
        secure = _is_https_request(request)
    if secure:
        kwargs["secure"] = True
    return kwargs

def client_ip(request: Any) -> str:
    try:
        forwarded = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        if request.client and request.client.host:
            return request.client.host
    except Exception:
        pass
    return "unknown"


def check_login_locked(ip: str) -> bool:
    return time.time() < _login_lock_until.get(ip, 0)


def record_login_failure(ip: str) -> None:
    _login_fail_counts[ip] += 1
    if _login_fail_counts[ip] >= LOGIN_MAX_FAILURES:
        _login_lock_until[ip] = time.time() + LOGIN_LOCK_SECONDS
        _login_fail_counts[ip] = 0


def clear_login_failures(ip: str) -> None:
    _login_fail_counts.pop(ip, None)
    _login_lock_until.pop(ip, None)

