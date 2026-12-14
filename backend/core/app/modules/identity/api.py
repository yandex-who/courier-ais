# Identity module
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.identity.service import IdentityService
from app.modules.identity.schemas import (
    LoginRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from common.security import TokenError, decode_access_token

router = APIRouter(prefix="/v1/auth", tags=["identity"])

security = HTTPBearer()


async def get_current_user_id(
    authorization: HTTPAuthorizationCredentials = Depends(security),
) -> int:
    """user_id из Bearer JWT. 401, если токен не передан или невалиден."""
    import os

    jwt_secret = os.environ.get("JWT_SECRET", "jwt_secret")
    try:
        token_data = decode_access_token(authorization.credentials, jwt_secret)
    except TokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token_data.user_id


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация пользователя",
    description="Создаёт нового пользователя. Возвращает JWT токены.",
)
async def register(req: RegisterRequest, db: AsyncSession = Depends(get_db_session)) -> TokenResponse:
    """Регистрация нового пользователя."""
    service = IdentityService(db)
    try:
        return await service.register(req)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Вход в систему",
    description="Проверяет credentials и выдаёт JWT токены.",
)
async def login(req: LoginRequest, db: AsyncSession = Depends(get_db_session)) -> TokenResponse:
    """Вход в систему."""
    service = IdentityService(db)
    try:
        return await service.login(req)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Обновить токен",
    description="Обновляет access_token на новый с помощью refresh_token.",
)
async def refresh(req: RefreshRequest, db: AsyncSession = Depends(get_db_session)) -> TokenResponse:
    """Обновление токена."""
    service = IdentityService(db)
    try:
        return await service.refresh_token(req.refresh_token)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Профиль текущего пользователя",
    description="Возвращает данные текущего авторизованного пользователя.",
)
async def me(
    user_id: int = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db_session),
) -> MeResponse:
    """Профиль пользователя (user_id берётся из Bearer токена)."""
    service = IdentityService(db)
    try:
        return await service.me(user_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
