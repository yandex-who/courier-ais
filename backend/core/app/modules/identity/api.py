"""Слой API модуля identity: HTTP-маршруты /v1/auth/*.

По ревью: HTTPBearer(auto_error=False) и ручной ответ 401 при отсутствии
токена — дефолт HTTPBearer(auto_error=True) на части версий FastAPI отвечал
403 Forbidden вместо 401 Unauthorized (мобильный клиент ждёт именно 401
для редиректа на логин). Общая 401-логика для всех модулей — app/dependencies.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import (
    get_current_user_id,
    get_db_session,
    revocation_store,
)
from app.modules.identity.schemas import (
    LoginRequest,
    LogoutRequest,
    LogoutResponse,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from app.modules.identity.service import (
    IdentityConflictError,
    IdentityError,
    IdentityService,
)

router = APIRouter(prefix="/v1/auth", tags=["identity"])


def _get_service(db: AsyncSession = Depends(get_db_session)) -> IdentityService:
    return IdentityService(db, revocation_store)


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация пользователя",
    description="Создаёт нового пользователя и выдаёт пару JWT токенов. "
                "Email строго local@domain.tld, пароль — минимум 8 символов, "
                "буквы и цифры. Клиент регистрируется сразу со `status='active'`; "
                "курьер — со `status='pending'` («Ожидает подтверждения», план М1) "
                "и профилем `core.couriers` (вне смены, лимит 10) одной "
                "транзакцией. Курьер может войти и увидеть свой статус через "
                "`/v1/auth/me`, но курьерские операции открываются только после "
                "одобрения админом (`POST /v1/admin/couriers/{user_id}/approve`). "
                "Повторная регистрация с занятым email или телефоном — 409.",
    responses={
        409: {
            "description": "Email или телефон уже зарегистрированы",
            "content": {"application/json": {
                "example": {"detail": "Пользователь с таким email уже существует"},
            }},
        },
    },
)
async def register(
    req: RegisterRequest, service: IdentityService = Depends(_get_service)
) -> TokenResponse:
    try:
        return await service.register(req)
    except IdentityConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except IdentityError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Вход в систему",
    description="Проверяет credentials и выдаёт пару JWT токенов "
                "(expires_in — срок жизни access-токена в миллисекундах).",
)
async def login(
    req: LoginRequest, service: IdentityService = Depends(_get_service)
) -> TokenResponse:
    try:
        return await service.login(req)
    except IdentityError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Обновить токены",
    description="Принимает refresh-токен (typ=refresh), отзывает его (ротация) "
                "и выдаёт новую пару. Access-токен здесь не принимается.",
)
async def refresh(
    req: RefreshRequest, service: IdentityService = Depends(_get_service)
) -> TokenResponse:
    try:
        return await service.refresh_tokens(req.refresh_token)
    except IdentityError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Выход (инвалидация refresh-токена)",
    description="Отзывает предъявленный refresh-токен по jti до истечения его "
                "срока. Refresh одноразовый: новый выдаётся только на /refresh "
                "(ротация). Повторный logout тем же токеном идемпотентен: "
                "revoked=False. Невалидный токен — 401.",
    responses={
        401: {
            "description": "Refresh-токен невалиден",
            "content": {"application/json": {
                "example": {"detail": "Invalid refresh token"}}},
        },
    },
)
async def logout(
    req: LogoutRequest, service: IdentityService = Depends(_get_service)
) -> LogoutResponse:
    """Инвалидация refresh-токена (эндпойнт /logout из ревью)."""
    try:
        return await service.logout(req.refresh_token)
    except IdentityError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Профиль текущего пользователя",
    description="Данные авторизованного пользователя: id, имя, email, телефон, "
                "роль, status (UI проверяет `user.status !== \"active\"`) и "
                "created_at.",
)
async def me(
    user_id: int = Depends(get_current_user_id),
    service: IdentityService = Depends(_get_service),
) -> MeResponse:
    try:
        return await service.me(user_id)
    except IdentityError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
