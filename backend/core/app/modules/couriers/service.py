"""Слой логики: правила предметной области. Данные берёт только через repository.py.

Карточка и список заказов курьера. Правило одно: курьер видит только заказы,
назначенные его профилю (orders.courier_id == core.couriers.id).

Идентификация профиля (ревью: STUB_COURIER_ID → courier_id из JWT):
api-слой передаёт сюда courier_id из claim-а токена; если claim-а нет
(старый токен), профиль достаётся из БД по couriers.user_id (DB-fallback).
Профиль не найден — AccessDeniedError (403, «не прошёл онбординг»).

Без фильтра по статусу в карточке — назначенному курьеру нужна карточка
и до забора, и в пути, и после доставки; при отказе диспетчера courier_id
обнуляется и заказ сам перестаёт быть видимым. В списке — только активные.
"""
from __future__ import annotations

from app.db.models import Order
from app.modules.couriers.repository import CourierRepository
from app.modules.orders.repository import OrderRepository
from app.modules.orders.service import AccessDeniedError, OrderNotFoundError


class CourierService:
    """Заказы, назначенные курьеру, с проверкой профиля."""

    def __init__(self, session) -> None:
        self.couriers = CourierRepository(session)
        self.orders = OrderRepository(session)

    async def get_profile_id_by_user_id(self, user_id: int) -> int | None:
        """users.id → core.couriers.id. None — профиля нет (DB-fallback)."""
        return await self.couriers.get_profile_id_by_user_id(user_id)

    async def get_assigned_order(self, order_id: int, courier_id: int) -> Order:
        """Карточка заказа, назначенного курьеру. Чужой/несуществующий → 404.

        courier_id — id профиля core.couriers (из claim-а JWT или DB-fallback).
        """
        order = await self.orders.get_by_id(order_id)
        if order is None or order.courier_id != courier_id:
            raise OrderNotFoundError
        return order

    async def list_assigned_orders(self, courier_id: int, limit: int = 50) -> list[Order]:
        """Активные заказы курьера (assigned / picked_up / in_transit), новые сверху."""
        return await self.orders.list_by_courier(courier_id, limit=limit)
