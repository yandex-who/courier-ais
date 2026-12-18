"""Слой данных: доступ к схеме БД `core` (и только к ней).

Реальный запрос для маппинга «JWT users.id → профиль core.couriers.id»:
orders.courier_id ссылается на профили, а в токене курьера лежит users.id.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Courier


class CourierRepository:
    """Чтение профилей курьеров из core.couriers."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_profile_by_user_id(self, user_id: int) -> Courier | None:
        """Профиль курьера по users.id (sub из JWT). 1:1 через uq_couriers_user_id."""
        res = await self.session.execute(
            select(Courier).where(Courier.user_id == user_id)
        )
        return res.scalar_one_or_none()

    async def get_profile_id_by_user_id(self, user_id: int) -> int | None:
        """Только id профиля по users.id — для DB-fallback, когда в JWT нет
        courier_id claim-а (старые токены). None — профиля нет."""
        res = await self.session.execute(
            select(Courier.id).where(Courier.user_id == user_id)
        )
        return res.scalar_one_or_none()

    async def get_profile_by_id(self, courier_id: int) -> Courier | None:
        """Профиль по couriers.id — обратный маппинг для событий (notify):
        courier_user_id в OrderSnapshot и previous_courier_user_id в
        order.released берутся из couriers.user_id, а не из couriers.id."""
        return await self.session.get(Courier, courier_id)
