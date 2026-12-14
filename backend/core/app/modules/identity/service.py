# Identity module
import os
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.modules.identity.repository import UserRepository
from app.modules.identity.schemas import (
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TokenResponse,
)
from app.modules.identity.security import verify_password
from common.security import create_access_token, decode_access_token

# Секрет для подписи JWT: из окружения (JWT_SECRET в .env), единый для всех модулей.
# Курьерский модуль читает ту же переменную — секрет должен совпадать.
JWT_SECRET = os.environ.get("JWT_SECRET", "jwt_secret")
REFRESH_TTL_MINUTES = 24 * 60 * 30  # 30 дней


class IdentityService:
    """Сервис для аутентификации."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.user_repo = UserRepository(session)

    async def register(self, req: RegisterRequest) -> TokenResponse:
        """Регистрация нового пользователя."""
        # Проверяем что пользователь уже существует
        existing = await self.user_repo.get_user_by_email(req.email)
        if existing:
            raise ValueError("User already exists")

        # Создаём пользователя (теперь с реальным хешем пароля)
        user = await self.user_repo.create_user(req)

        access_token = create_access_token(user.id, user.role, JWT_SECRET)
        refresh_token = create_access_token(user.id, user.role, JWT_SECRET, ttl_minutes=REFRESH_TTL_MINUTES)

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
        )

    async def login(self, req: LoginRequest) -> TokenResponse:
        """Вход в систему."""
        user = await self.user_repo.get_user_by_email(req.email)
        if not user or not verify_password(req.password, user.password_hash):
            raise ValueError("Invalid credentials")

        access_token = create_access_token(user.id, user.role, JWT_SECRET)
        refresh_token = create_access_token(user.id, user.role, JWT_SECRET, ttl_minutes=REFRESH_TTL_MINUTES)

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
        )

    async def me(self, user_id: int) -> MeResponse:
        """Получить профиль текущего пользователя."""
        user = await self.user_repo.get_user_by_id(user_id)
        if not user:
            raise ValueError("User not found")

        return MeResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            phone=user.phone,
            role=user.role.value if hasattr(user.role, "value") else user.role,
        )

    async def refresh_token(self, refresh_token: str) -> TokenResponse:
        """Обновить токен."""
        try:
            token_data = decode_access_token(refresh_token, JWT_SECRET)
        except Exception:
            raise ValueError("Invalid refresh token")

        user = await self.user_repo.get_user_by_id(token_data.user_id)
        if not user:
            raise ValueError("User not found")

        access_token = create_access_token(user.id, user.role, JWT_SECRET)
        new_refresh_token = create_access_token(user.id, user.role, JWT_SECRET, ttl_minutes=REFRESH_TTL_MINUTES)

        return TokenResponse(
            access_token=access_token,
            refresh_token=new_refresh_token,
            token_type="bearer",
        )
