# Identity module
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import Role, ShiftStatus
from app.db.models import Courier, User
from app.modules.identity.schemas import RegisterRequest
from app.modules.identity.security import hash_password

# План М1: «клиент регистрируется сразу „Активна“, курьер — „Ожидает
# подтверждения“ и на курьерские роуты не попадает».
_STATUS_ACTIVE = "active"
_STATUS_PENDING = "pending"


class UserRepository:
    """Репозиторий для работы с пользователями."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_user(self, req: RegisterRequest) -> User:
        """Создать пользователя; курьеру — сразу профиль core.couriers.

        План М1: клиент — сразу «Активна», курьер — «Ожидает подтверждения».
        Профиль курьера создаётся в ТОЙ ЖЕ транзакции, что и пользователь
        (репорт Паши: раньше профиль не создавался вовсе, и все курьерские
        роуты после входа падали с 403 «Courier profile not found»).
        Одобрение админом меняет только users.status → 'active'
        (см. admin/service.approve_courier).
        """
        is_courier = req.role == Role.COURIER.value
        user = User(
            name=req.name,
            email=req.email,
            phone=req.phone,
            password_hash=hash_password(req.password),
            role=req.role,
            status=_STATUS_PENDING if is_courier else _STATUS_ACTIVE,
        )
        self.session.add(user)
        await self.session.flush()  # id нужен профилю — один коммит на пару

        if is_courier:
            # Те же дефолты, что раньше давал admin approve: вне смены,
            # лимит 10 (миграция 0002).
            self.session.add(
                Courier(
                    user_id=user.id,
                    shift_status=ShiftStatus.OFF,
                    max_active_orders=10,
                )
            )

        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def get_user_by_email(self, email: str) -> User | None:
        """Получить пользователя по email."""
        result = await self.session.execute(
            select(User).where(User.email == email)
        )
        return result.scalar_one_or_none()

    async def get_user_by_phone(self, phone: str) -> User | None:
        """Получить пользователя по телефону."""
        result = await self.session.execute(
            select(User).where(User.phone == phone)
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
