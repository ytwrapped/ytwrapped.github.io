from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import Request
from fastapi.responses import Response

from .config import Settings
from .db import Database
from .errors import ApiError
from .ratelimit import login_guard

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)


def hash_password(password: str) -> str:
    if len(password) < 10:
        raise ValueError("Пароль должен быть не короче 10 символов.")
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    if not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def ua_hash(user_agent: str) -> str:
    return hashlib.sha256((user_agent or "").encode("utf-8")).hexdigest()[:24]


def create_session(db: Database, settings: Settings, ip_hash: str, ua: str) -> tuple[str, str, str]:
    token = secrets.token_urlsafe(36)
    csrf = secrets.token_urlsafe(28)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=max(1, min(settings.session_ttl_hours, 168)))
    db.run(
        "INSERT INTO admin_sessions(token_hash, csrf, created_at, expires_at, ip_hash, ua_hash) VALUES(?,?,?,?,?,?)",
        (
            _token_hash(token),
            csrf,
            now.isoformat(timespec="seconds"),
            expires.isoformat(timespec="seconds"),
            ip_hash,
            ua_hash(ua),
        ),
    )
    db.run("DELETE FROM admin_sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),))
    return token, csrf, expires.isoformat(timespec="seconds")


def set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    max_age = max(1, min(settings.session_ttl_hours, 168)) * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.session_cookie_name, path="/")


def current_session(request: Request) -> dict | None:
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    token = request.cookies.get(settings.session_cookie_name)
    if not token or len(token) > 200:
        return None
    row = db.one("SELECT * FROM admin_sessions WHERE token_hash=?", (_token_hash(token),))
    if not row:
        return None
    expires = datetime.fromisoformat(row["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        db.run("DELETE FROM admin_sessions WHERE token_hash=?", (row["token_hash"],))
        return None
    return dict(row)


def require_admin(request: Request) -> dict:
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        session = current_session(request)
        if not session:
            raise ApiError("unauthorized", "Требуется вход в административную панель.", 401)
        header = request.headers.get("x-csrf-token", "")
        if not header or not secrets.compare_digest(header, session["csrf"]):
            raise ApiError("csrf_failed", "Проверка CSRF не пройдена. Обнови страницу.", 403)
        _check_origin(request)
        return session
    return require_session(request)


def require_session(request: Request) -> dict:
    session = current_session(request)
    if not session:
        raise ApiError("unauthorized", "Требуется вход в административную панель.", 401)
    return session


def _check_origin(request: Request) -> None:
    settings: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    if not origin:
        return
    allowed = set(settings.allowed_origins) | {settings.public_api_url}
    if origin.rstrip("/") not in allowed:
        raise ApiError("origin_failed", "Запрос с недопустимого источника.", 403)


def login_allowed(ip: str) -> tuple[bool, int]:
    return login_guard.allowed(ip)


def login_failed(ip: str) -> None:
    login_guard.fail(ip)


def login_success(ip: str) -> None:
    login_guard.success(ip)
