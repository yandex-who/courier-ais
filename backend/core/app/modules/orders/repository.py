"""Слой данных: доступ к схеме БД `core` (и только к ней).

Реальные запросы для карточки/списка заказов. Запись заказов (создание,
смена статуса) — в следующих итерациях, с оптимистичной блокировкой version.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus
from app.db.models import Order

# Статусы, в которых заказ числится «рабочим» для курьера.
ACTIVE_COURIER_STATUSES = (
    OrderStatus.ASSIGNED,
    OrderStatus.PICKED_UP,
    OrderStatus.IN_TRANSIT,
)


class OrderRepository:
    """Чтение заказов из core.orders."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, order_id: int) -> Order | None:
        """Заказ по PK или None."""
        return await self.session.get(Order, order_id)

    async def list_by_courier(
        self, courier_id: int, limit: int = 50
    ) -> list[Order]:
        """Активные заказы курьера (assigned / picked_up / in_transit), новые сверху.

        courier_id — id профиля в core.couriers (FK orders.courier_id).
        Доставленные и отменённые в рабочий список курьера не попадают.
        """
        res = await self.session.execute(
            select(Order)
            .where(Order.courier_id == courier_id)
            .where(Order.status.in_(ACTIVE_COURIER_STATUSES))
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
        )
        return list(res.scalars().all())
