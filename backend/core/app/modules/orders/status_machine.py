"""
Чистая функция переходов статусов заказа.
Без БД, без побочных эффектов — детерминирована по входам.
Логика предметной области (правила из диаграммы состояний ЛР1).

Правила:
  Создан → Назначен → Забран → В пути → Доставлен
  Назначен → Создан (отказ курьера / снятие)
  Отмена: клиент и партнёр — только до «Забран»
  Отмена: администратор — на любом статусе, кроме «Доставлен»
  «Доставлен» и «Отменён» — конечные
"""
from __future__ import annotations

from enum import Enum
from typing import Set


class OrderStatus(str, Enum):
    """Статус заказа (значения попадают в БД и в OpenAPI как строки)."""
    CREATED = "created"        # Создан
    ASSIGNED = "assigned"      # Назначен
    PICKED_UP = "picked_up"    # Забран
    IN_TRANSIT = "in_transit"  # В пути
    DELIVERED = "delivered"    # Доставлен (конечный)
    CANCELLED = "cancelled"    # Отменён (конечный)


class InitiatorRole(str, Enum):
    """Роль инициатора перехода статуса."""
    CLIENT = "client"
    COURIER = "courier"
    PARTNER = "partner"
    ADMIN = "admin"
    SYSTEM = "system"


class TransitionError(Exception):
    """Недопустимый переход статуса."""


# Основной поток: Создан → Назначен → Забран → В пути → Доставлен
_MAIN_FLOW: dict[OrderStatus, OrderStatus] = {
    OrderStatus.CREATED:    OrderStatus.ASSIGNED,
    OrderStatus.ASSIGNED:   OrderStatus.PICKED_UP,
    OrderStatus.PICKED_UP:  OrderStatus.IN_TRANSIT,
    OrderStatus.IN_TRANSIT: OrderStatus.DELIVERED,
}

# Конечные статусы — из них выходить нельзя.
_FINAL: Set[OrderStatus] = {OrderStatus.DELIVERED, OrderStatus.CANCELLED}

# Статусы, на которых клиент/партнёр ещё могут отменить (до «Забран» включительно
# по правилу «до Забран» — то есть CREATED и ASSIGNED; PICKED_UP уже нельзя).
_CANCEL_ALLOWED_BEFORE: Set[OrderStatus] = {OrderStatus.CREATED, OrderStatus.ASSIGNED}


def transition(
    current: OrderStatus,
    target: OrderStatus,
    role: InitiatorRole,
) -> OrderStatus:
    """
    Чистая функция: возвращает новый статус или бросает TransitionError.

    Параметры:
        current: текущий статус заказа.
        target:  целевой статус.
        role:    роль инициатора перехода.

    Возвращает:
        Новый статус (равен target, если переход разрешён).

    Бросает:
        TransitionError — если переход недопустим.
    """
    # 0. Из конечного статуса выходить нельзя никак.
    if current in _FINAL:
        raise TransitionError(
            f"Статус {current.value!r} — конечный, переход невозможен"
        )

    # 1. Отмена заказа.
    if target == OrderStatus.CANCELLED:
        if role == InitiatorRole.ADMIN:
            # Админ может отменить на любом статусе, кроме «Доставлен».
            # Проверка DELIVERED уже покрыта пунктом 0, но оставим явно для читаемости.
            if current == OrderStatus.DELIVERED:
                raise TransitionError("Админ не может отменить доставленный заказ")
            return OrderStatus.CANCELLED
        if role in (InitiatorRole.CLIENT, InitiatorRole.PARTNER):
            if current not in _CANCEL_ALLOWED_BEFORE:
                raise TransitionError(
                    f"{role.value!r} не может отменить заказ в статусе {current.value!r}"
                )
            return OrderStatus.CANCELLED
        # Курьер и Система не отменяют заказы.
        raise TransitionError(
            f"Роль {role.value!r} не имеет права отменять заказы"
        )

    # 2. Снятие курьера / отказ курьера: Назначен → Создан.
    #    Разрешено только системе (автоназначение не нашло курьера, отказ курьера)
    #    и администратору (ручное снятие). Клиент и партнёр снять не могут.
    if current == OrderStatus.ASSIGNED and target == OrderStatus.CREATED:
        if role not in (InitiatorRole.SYSTEM, InitiatorRole.ADMIN):
            raise TransitionError(
                f"Роль {role.value!r} не имеет права снимать курьера с заказа"
            )
        return OrderStatus.CREATED

    # 3. Основной поток.
    expected = _MAIN_FLOW.get(current)
    if target != expected:
        raise TransitionError(
            f"Переход {current.value!r} → {target.value!r} не разрешён"
        )
    return target
