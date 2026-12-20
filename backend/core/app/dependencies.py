"""Общие FastAPI-зависимости сервиса core: Bearer JWT + отзыв токенов.

Один источник 401-логики для всех модулей (identity / couriers / orders /
admin / reports):
- HTTPBearer(auto_error=False) + ручной 401 (ревью: дефолтный HTTPBearer
  на части версий FastAPI отвечал 403 вместо 401);
- проверка подписи/срока/типа токена (access);
- проверка отзыва jti (logout / ротация refresh).
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import JWT_SECRET, REVOCATION_REDIS_URL
from app.db.session import get_db_session
from common.enums import Role
from common.revocation import RevocationStore, create_revocation_store
from common.security import TokenData, TokenError, decode_access_token

# Схема попадает в OpenAPI (components.securitySchemes.HTTPBearer).
security = HTTPBearer(auto_error=False)

# Хранилище отозванных токенов: Redis, если настроен, иначе in-memory.
revocation_store: RevocationStore = create_revocation_store(REVOCATION_REDIS_URL)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_token_data(
    authorization: HTTPAuthorizationCredentials | None = Depends(security),
) -> TokenData:
    """Проверить Bearer access-JWT и вернуть TokenData.

    401 — токен не передан, невалиден, истёк, отозван или не access-типа.
    Роль НЕ проверяется здесь: допуск зависит от конкретного эндпойнта.
    """
    if authorization is None or not authorization.credentials:
        raise _unauthorized("JWT token is required")
    try:
        token_data = decode_access_token(authorization.credentials, JWT_SECRET)
    except TokenError:
        raise _unauthorized("Invalid or expired token")
    if token_data.jti and await revocation_store.is_revoked(token_data.jti):
        raise _unauthorized("Token has been revoked")
    return token_data


async def get_current_user_id(
    token_data: TokenData = Depends(get_token_data),
) -> int:
    """user_id из проверенного токена (для /v1/auth/me)."""
    return token_data.user_id


async def get_current_admin(
    token_data: TokenData = Depends(get_token_data),
) -> tuple[int, str]:
    """(user_id, role) из проверенного токена; роль — строго admin, иначе 403.

    Единая точка проверки роли для модулей admin и reports (M5/M6): допуск
    админских эндпойнтов не должен зависеть от того, какой модуль его
    проверяет. Роль не админ — 403 (токен при этом уже проверен: 401 без
    токена разрулит get_token_data). user_id — инициатор операций (уходит
    в журнал status_history и события как initiator_id).
    """
    role_value = (
        token_data.role.value if hasattr(token_data.role, "value") else token_data.role
    )
    if role_value != Role.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return token_data.user_id, role_value


# Реэкспорт для удобства импорта в модулях.
__all__ = [
    "security",
    "revocation_store",
    "get_token_data",
    "get_current_user_id",
    "get_current_admin",
    "get_db_session",
    "AsyncSession",
]
