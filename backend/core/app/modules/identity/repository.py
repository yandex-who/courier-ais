# Identity module
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Courier, User
from app.modules.identity.schemas import RegisterRequest
from app.modules.identity.security import hash_password


class UserRepository:
    """Репозиторий для работы с пользователями."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_user(self, req: RegisterRequest) -> User:
        """Создать нового пользователя."""
        user = User(
            name=req.name,
            email=req.email,
            phone=req.phone,
            password_hash=hash_password(req.password),
            role=req.role,
        )
        self.session.add(user)
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def get_user_by_email(self, email: str) -> User | None:
        """Получить пользователя по email."""
        result = await self.session.execute(
            select(User).where(User.email == email)
        )
        return result.scalar_one_or_none()

    async def get_user_by_id(self, user_id: int) -> User | None:
        """Получить пользователя по ID."""
        result = await self.session.execute(
            select(User).where(User.id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_courier_profile_id(self, user_id: int) -> int | None:
        """id профиля курьера (core.couriers.id) по users.id.

        Может отсутствовать (онбординг не пройден) — тогда токен курьера
        выпускается без courier_id claim, а модуль couriers при необходимости
        достанет профиль из БД (DB-fallback).
        """
        result = await self.session.execute(
            select(Courier.id).where(Courier.user_id == user_id)
        )
        return result.scalar_one_or_none()
