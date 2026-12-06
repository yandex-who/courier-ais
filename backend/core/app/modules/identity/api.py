"""
Слой API модуля identity: аутентификация и доступ.
Заглушки для OpenAPI v0 — логики нет, эндпойнты возвращают примеры.
"""
from datetime import datetime, timezone

from fastapi import APIRouter

from common.enums import Role
from app.modules.identity.schemas import (
    LoginRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)

router = APIRouter(prefix="/v1/auth", tags=["identity"])


@router.post(
    "/register",
    response_model=MeResponse,
    status_code=201,
    summary="Регистрация пользователя",
    description="Регистрация нового клиента или курьера. Заглушка — возвращает пример.",
)
def register(req: RegisterRequest) -> MeResponse:
    return MeResponse(
        id=1,
        name=req.name,
        email=req.email,
        phone=req.phone,
        role=req.role,
        status="active",
        created_at=datetime.now(timezone.utc),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Вход в систему",
)
def login(req: LoginRequest) -> TokenResponse:
    return TokenResponse(
        access_token="eyJhbGciOi.example-access-token",
        refresh_token="eyJhbGciOi.example-refresh-token",
        token_type="bearer",
        expires_in=900,
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Обновить access-токен",
)
def refresh(req: RefreshRequest) -> TokenResponse:
    return TokenResponse(
        access_token="eyJhbGciOi.new-access-token",
        refresh_token="eyJhbGciOi.new-refresh-token",
        token_type="bearer",
        expires_in=900,
    )


@router.post(
    "/logout",
    summary="Выйти",
    description="Инвалидирует текущую пару токенов. Заглушка.",
)
def logout() -> dict:
    return {"status": "ok"}


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Профиль текущего пользователя",
)
def me() -> MeResponse:
    return MeResponse(
        id=1,
        name="Иван Иванов",
        email="ivan@example.com",
        phone="+79111234567",
        role=Role.CLIENT,
        status="active",
        created_at=datetime.now(timezone.utc),
    )
