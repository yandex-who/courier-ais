"""common.security — выпуск и проверка JWT (HS256).

Разные типы токенов различаются claim-ом `typ`:
    - `access`  — короткоживущий (access TTL, дефолт 15 минут);
    - `refresh` — долгоживущий (refresh TTL, дефолт 30 дней), предъявляется
      ТОЛЬКО на /v1/auth/refresh и /v1/auth/logout.

Refresh-токен больше не урезается до потолка access-TTL (замечание ревью:
REFRESH_TTL_MINUTES в 30 дней молча урезался до 24 часов): у refresh-токена
свой TTL без ограничений, а decode-функции проверяют, что предъявлен именно
ожидаемый тип токена — refresh-током нельзя ходить по API, access-током
нельзя обновляться.

У каждого токена есть уникальный `jti` — по нему сервис identity
инвалидировует конкретный токен при logout (jti -> revoked, до его exp).

`courier_id` кладётся в payload опционально: при выпуске токена курьеру
identity записывает id его профиля в core.couriers — так модулю couriers
не нужно ходить в БД за маппингом users.id -> couriers.id на каждый запрос
(сохранён и DB-fallback для старых токенов без claim-а).
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt

# TTL по умолчанию; в сервисе core переопределяются из env (см. app/config.py).
DEFAULT_ACCESS_TTL_MINUTES = 15
DEFAULT_REFRESH_TTL_MINUTES = 24 * 60 * 30  # 30 дней

TYPE_ACCESS = "access"
TYPE_REFRESH = "refresh"


class TokenError(Exception):
    """Невалидный или просроченный токен."""


@dataclass
class TokenData:
    """Полезная нагрузка токена."""
    user_id: int
    role: Any
    typ: str = TYPE_ACCESS                # access | refresh
    jti: str = ""                         # уникальный id токена (для отзыва)
    courier_id: Optional[int] = None       # id профиля core.couriers (для роли courier)
    expires_at: Optional[datetime] = None  # exp — чтобы вернуть expires_in клиенту
    raw_payload: dict = field(default_factory=dict)


def _jti() -> str:
    """Уникальный jti: 16 случайных байт в hex."""
    return secrets.token_hex(16)


def _create_token(
    user_id: int,
    role: Any,
    secret: str,
    typ: str,
    ttl_minutes: int,
    courier_id: Optional[int],
    algorithm: str = "HS256", 
) -> str:
    """Общий выпуск JWT. role — строка или Role-enum."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": getattr(role, "value", role),
        "typ": typ,
        "jti": _jti(),
        "iat": now,
        "exp": now + timedelta(minutes=ttl_minutes),
    }
    if courier_id is not None:
        payload["courier_id"] = courier_id
    return jwt.encode(payload, secret, algorithm="HS256")


def create_access_token(
    user_id: int,
    role: Any,
    secret: str,
    ttl_minutes: int = DEFAULT_ACCESS_TTL_MINUTES,
    courier_id: Optional[int] = None,
    algorithm: str = "HS256",
) -> str:
    """Выпустить access-токен (typ=access)."""
    return _create_token(user_id, role, secret, TYPE_ACCESS, ttl_minutes, courier_id)


def create_refresh_token(
    user_id: int,
    role: Any,
    secret: str,
    ttl_minutes: int = DEFAULT_REFRESH_TTL_MINUTES,
    courier_id: Optional[int] = None,
    algorithm: str = "HS256",
) -> str:
    """Выпустить refresh-токен (typ=refresh). TTL без потолка: 30 дней живут 30 дней."""
    return _create_token(user_id, role, secret, TYPE_REFRESH, ttl_minutes, courier_id)


def _decode_token(token: str, secret: str, algorithm: str = "HS256") -> TokenData:
    """Проверить подпись и срок, собрать TokenData. Бросает TokenError."""
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise TokenError(str(e)) from e
    try:
        user_id = int(payload["sub"])
        role = payload["role"]
    except (KeyError, ValueError) as e:
        raise TokenError("Malformed token payload") from e

    exp = payload.get("exp")
    expires_at = None
    if isinstance(exp, (int, float)):
        expires_at = datetime.fromtimestamp(exp, tz=timezone.utc)

    return TokenData(
        user_id=user_id,
        role=role,
        typ=payload.get("typ", TYPE_ACCESS),
        jti=str(payload.get("jti", "")),
        courier_id=payload.get("courier_id"),
        expires_at=expires_at,
        raw_payload=payload,
    )


def decode_access_token(token: str, secret: str, algorithm: str = "HS256") -> TokenData:
    """Проверить access-токен (typ=access). Refresh-токен здесь отклоняется."""
    data = _decode_token(token, secret)
    if data.typ != TYPE_ACCESS:
        raise TokenError("Wrong token type: access token required")
    return data


def decode_refresh_token(token: str, secret: str, algorithm: str = "HS256") -> TokenData:
    """Проверить refresh-токен (typ=refresh). Access-токен здесь отклоняется."""
    data = _decode_token(token, secret)
    if data.typ != TYPE_REFRESH:
        raise TokenError("Wrong token type: refresh token required")
    return data
