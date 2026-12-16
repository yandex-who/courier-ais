"""Слой логики: правила предметной области. Данные берёт только через repository.py.

Правила доступа к карточке заказа («участники»):

| Роль      | Доступ                                            | Нет доступа |
|-----------|---------------------------------------------------|-------------|
| client    | заказ, где orders.client_id == его users.id       | 404         |
| courier   | заказ, где orders.courier_id == его профиль (core.couriers.id по users.id из JWT); любой статус — курьеру нужна карточка и в пути, и после доставки | 404 |
| admin     | все заказы (staff)                                | —           |

Семантика ошибок (не раскрываем существование чужих заказов):
- 401 — токен не передан / невалиден / истёк (проверка в api-слое);
- 403 — роль не допущена к эндпойнту вообще, либо у курьера нет профиля
  в core.couriers (неучтённый курьер);
- 404 — заказ не существует ИЛИ существует, но вызывающий не его участник.

Партнёры (role отсутствует в JWT — они ходят с api-key) читают свои заказы
через модуль partners, в этот эндпойнт не входят.
"""
from __future__ import annotations

from common.enums import Role
from app.db.models import Order
from app.modules.couriers.repository import CourierRepository
from app.modules.orders.repository import OrderRepository


class OrderNotFoundError(Exception):
    """Заказ не найден или вызывающий не является его участником (→ 404)."""


class AccessDeniedError(Exception):
    """Роль/профиль не позволяют читать заказ этим эндпойнтом (→ 403)."""


class OrderService:
    """Чтение заказов с проверкой доступа по роли из JWT."""

    def __init__(self, session) -> None:
        self.orders = OrderRepository(session)
        self.couriers = CourierRepository(session)

    async def get_for_user(self, order_id: int, user_id: int, role: str) -> Order:
        """Карточка заказа для участника. Иначе OrderNotFoundError/AccessDeniedError."""
        if role == Role.ADMIN.value:
            order = await self.orders.get_by_id(order_id)
            if order is None:
                raise OrderNotFoundError
            return order

        if role == Role.CLIENT.value:
            order = await self.orders.get_by_id(order_id)
            if order is None or order.client_id != user_id:
                raise OrderNotFoundError
            return order

        if role == Role.COURIER.value:
            profile = await self.couriers.get_profile_by_user_id(user_id)
            if profile is None:
                # JWT с ролью courier есть, а профиля в core.couriers нет —
                # неучтённый курьер, данные заказов ему не отдаём.
                raise AccessDeniedError("Courier profile not found")
            order = await self.orders.get_by_id(order_id)
            if order is None or order.courier_id != profile.id:
                raise OrderNotFoundError
            return order

        raise AccessDeniedError("Role not allowed")
