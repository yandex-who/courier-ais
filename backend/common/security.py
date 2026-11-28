from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

from common.enums import Role

MAX_TTL_MINUTES = 24 * 60


class TokenError(Exception):
    """Токен недействителен, просрочен или повреждён."""


@dataclass(frozen=True)
class TokenData:
    user_id: int
    role: Role
    expires_at: datetime


def create_access_token(
    user_id: int,
    role: Role | str,
    secret: str,
    ttl_minutes: int = MAX_TTL_MINUTES,
    algorithm: str = "HS256",
) -> str:
    ttl = min(ttl_minutes, MAX_TTL_MINUTES)  # срок никогда не больше 24 часов
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": Role(role).value,
        "iat": now,
        "exp": now + timedelta(minutes=ttl),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_access_token(token: str, secret: str, algorithm: str = "HS256") -> TokenData:
    try:
        data = jwt.decode(token, secret, algorithms=[algorithm], options={"require": ["exp", "sub"]})
        return TokenData(
            user_id=int(data["sub"]),
            role=Role(data["role"]),
            expires_at=datetime.fromtimestamp(data["exp"], tz=timezone.utc),
        )
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise TokenError(str(exc)) from exc


def generate_api_key(test: bool) -> str:
    """Ключ партнёра. Показывается один раз, в базе хранится только хэш."""
    kind = "test" if test else "live"
    return f"ck_{kind}_{secrets.token_urlsafe(32)}"


def hash_api_key(key: str) -> str:
    """SHA-256 в hex = 64 символа (поле «Хэш ключа API», строка 64)."""
    return hashlib.sha256(key.encode()).hexdigest()
