"""Юнит-тесты чистой функции переходов статусов заказа. Без БД."""
import pytest

from common.enums import Initiator, OrderStatus

from app.modules.orders.status_machine import (
    TransitionError,
    transition,
)


# --- Разрешённые переходы ---

@pytest.mark.parametrize("current,target,initiator", [
    # Основной поток: Создан → Назначен → Забран → В пути → Доставлен
    (OrderStatus.CREATED,    OrderStatus.ASSIGNED,   Initiator.SYSTEM),
    (OrderStatus.ASSIGNED,   OrderStatus.PICKED_UP,  Initiator.COURIER),
    (OrderStatus.PICKED_UP,  OrderStatus.IN_TRANSIT, Initiator.COURIER),
    (OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED,  Initiator.COURIER),
    # Снятие курьера / отказ курьера: Назначен → Создан
    # (отказ курьера — courier, снятие — system/admin)
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    Initiator.SYSTEM),
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    Initiator.ADMIN),
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    Initiator.COURIER),
    # Отмена клиентом — до «Забран»
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  Initiator.CLIENT),
    (OrderStatus.ASSIGNED,   OrderStatus.CANCELLED,  Initiator.CLIENT),
    # Отмена партнёром — до «Забран»
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  Initiator.PARTNER),
    (OrderStatus.ASSIGNED,   OrderStatus.CANCELLED,  Initiator.PARTNER),
    # Отмена админом — на любом не-доставленном и не-конечном
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  Initiator.ADMIN),
    (OrderStatus.ASSIGNED,   OrderStatus.CANCELLED,  Initiator.ADMIN),
    (OrderStatus.PICKED_UP,  OrderStatus.CANCELLED,  Initiator.ADMIN),
    (OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED,  Initiator.ADMIN),
])
def test_allowed_transitions(current, target, initiator):
    assert transition(current, target, initiator) == target


# --- Запрещённые переходы ---

@pytest.mark.parametrize("current,target,initiator", [
    # Из конечного нельзя выйти (любым initiator)
    (OrderStatus.DELIVERED,  OrderStatus.CANCELLED,  Initiator.ADMIN),
    (OrderStatus.CANCELLED,  OrderStatus.CREATED,    Initiator.SYSTEM),
    (OrderStatus.DELIVERED,  OrderStatus.CREATED,    Initiator.SYSTEM),
    # Курьер не может отменять заказ
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  Initiator.COURIER),
    # Клиент не может отменить после «Забран»
    (OrderStatus.PICKED_UP,  OrderStatus.CANCELLED,  Initiator.CLIENT),
    (OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED,  Initiator.CLIENT),
    # Партнёр не может отменить после «Забран»
    (OrderStatus.PICKED_UP,  OrderStatus.CANCELLED,  Initiator.PARTNER),
    (OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED,  Initiator.PARTNER),
    # Через статус перепрыгивать нельзя
    (OrderStatus.CREATED,    OrderStatus.PICKED_UP,  Initiator.SYSTEM),
    (OrderStatus.ASSIGNED,   OrderStatus.IN_TRANSIT, Initiator.COURIER),
    (OrderStatus.CREATED,    OrderStatus.DELIVERED,  Initiator.SYSTEM),
    # Backward по основному потоку нельзя
    (OrderStatus.PICKED_UP,  OrderStatus.ASSIGNED,   Initiator.COURIER),
    (OrderStatus.IN_TRANSIT, OrderStatus.PICKED_UP,  Initiator.COURIER),
    # Снятие курьера клиентом/партнёром — нельзя
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    Initiator.CLIENT),
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    Initiator.PARTNER),
    # «Создан → Создан» — не переход
    (OrderStatus.CREATED,    OrderStatus.CREATED,    Initiator.SYSTEM),
])
def test_forbidden_transitions(current, target, initiator):
    with pytest.raises(TransitionError):
        transition(current, target, initiator)


# --- Idempotency / чистота функции ---

def test_function_is_pure():
    """Один и тот же вход всегда даёт один и тот же выход."""
    r1 = transition(OrderStatus.CREATED, OrderStatus.ASSIGNED, Initiator.SYSTEM)
    r2 = transition(OrderStatus.CREATED, OrderStatus.ASSIGNED, Initiator.SYSTEM)
    assert r1 == r2 == OrderStatus.ASSIGNED


def test_enum_string_values():
    """Строковые значения статусов зафиксированы для БД и OpenAPI."""
    assert OrderStatus.CREATED.value == "created"
    assert OrderStatus.DELIVERED.value == "delivered"
    assert OrderStatus.CANCELLED.value == "cancelled"
