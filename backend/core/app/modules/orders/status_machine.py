"""
Чистая функция переходов статусов заказа.
Без БД, без побочных эффектов — детерминирована по входам.
Логика предметной области (правила из диаграммы состояний ЛР1).

Перечисления берём из common.enums — локальных копий НЕ заводим.
"""
from __future__ import annotations

from common.enums import Initiator, OrderStatus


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
_FINAL: set[OrderStatus] = {OrderStatus.DELIVERED, OrderStatus.CANCELLED}

# Статусы, на которых клиент/партнёр ещё могут отменить (до «Забран»).
_CANCEL_ALLOWED_BEFORE: set[OrderStatus] = {OrderStatus.CREATED, OrderStatus.ASSIGNED}


def transition(
    current: OrderStatus,
    target: OrderStatus,
    initiator: Initiator,
) -> OrderStatus:
    """
    Чистая функция: возвращает новый статус или бросает TransitionError.

    Параметры:
        current:   текущий статус заказа.
        target:    целевой статус.
        initiator: роль инициатора перехода (Initiator из common.enums).

    Возвращает:
        Новый статус (равен target, если переход разрешён).

    Бросает:
        TransitionError — если переход недопустим.

    Правила:
      Создан → Назначен → Забран → В пути → Доставлен
      Назначен → Создан (отказ курьера — courier, снятие — admin/system)
      Отмена: клиент и партнёр — только до «Забран»
      Отмена: администратор — на любом статусе, кроме «Доставлен»
      «Доставлен» и «Отменён» — конечные
    """
    # 0. Из конечного статуса выходить нельзя никак.
    if current in _FINAL:
        raise TransitionError(
            f"Статус {current.value!r} — конечный, переход невозможен"
        )

    # 1. Отмена заказа.
    if target == OrderStatus.CANCELLED:
        if initiator == Initiator.ADMIN:
            # Админ может отменить на любом статусе, кроме «Доставлен».
            if current == OrderStatus.DELIVERED:
                raise TransitionError("Админ не может отменить доставленный заказ")
            return OrderStatus.CANCELLED
        if initiator in (Initiator.CLIENT, Initiator.PARTNER):
            if current not in _CANCEL_ALLOWED_BEFORE:
                raise TransitionError(
                    f"{initiator.value!r} не может отменить заказ в статусе {current.value!r}"
                )
            return OrderStatus.CANCELLED
        # Курьер и Система не отменяют заказы.
        raise TransitionError(
            f"Роль {initiator.value!r} не имеет права отменять заказы"
        )

    # 2. Снятие курьера / отказ курьера: Назначен → Создан.
    #    Разрешено курьеру (отказ), системе (служебное снятие) и
    #    администратору (ручное снятие). Клиент и партнёр снять не могут.
    if current == OrderStatus.ASSIGNED and target == OrderStatus.CREATED:
        if initiator not in (
            Initiator.SYSTEM,
            Initiator.ADMIN,
            Initiator.COURIER,
        ):
            raise TransitionError(
                f"Роль {initiator.value!r} не имеет права снимать курьера с заказа"
            )
        return OrderStatus.CREATED

    # 3. Основной поток.
    expected = _MAIN_FLOW.get(current)
    if target != expected:
        raise TransitionError(
            f"Переход {current.value!r} → {target.value!r} не разрешён"
        )
    return target
