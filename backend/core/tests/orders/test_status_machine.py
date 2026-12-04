"""Юнит-тесты чистой функции переходов статусов заказа. Без БД."""
import pytest

from app.modules.orders.status_machine import (
    InitiatorRole,
    OrderStatus,
    TransitionError,
    transition,
)


# --- Разрешённые переходы ---

@pytest.mark.parametrize("current,target,role", [
    # Основной поток: Создан → Назначен → Забран → В пути → Доставлен
    (OrderStatus.CREATED,    OrderStatus.ASSIGNED,   InitiatorRole.SYSTEM),
    (OrderStatus.ASSIGNED,   OrderStatus.PICKED_UP,  InitiatorRole.COURIER),
    (OrderStatus.PICKED_UP,  OrderStatus.IN_TRANSIT, InitiatorRole.COURIER),
    (OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED,  InitiatorRole.COURIER),
    # Снятие курьера / отказ курьера: Назначен → Создан
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    InitiatorRole.SYSTEM),
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    InitiatorRole.ADMIN),
    # Отмена клиентом — до «Забран»
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  InitiatorRole.CLIENT),
    (OrderStatus.ASSIGNED,   OrderStatus.CANCELLED,  InitiatorRole.CLIENT),
    # Отмена партнёром — до «Забран»
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  InitiatorRole.PARTNER),
    (OrderStatus.ASSIGNED,   OrderStatus.CANCELLED,  InitiatorRole.PARTNER),
    # Отмена админом — на любом не-доставленном и не-конечном
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  InitiatorRole.ADMIN),
    (OrderStatus.ASSIGNED,   OrderStatus.CANCELLED,  InitiatorRole.ADMIN),
    (OrderStatus.PICKED_UP,  OrderStatus.CANCELLED,  InitiatorRole.ADMIN),
    (OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED,  InitiatorRole.ADMIN),
])
def test_allowed_transitions(current, target, role):
    assert transition(current, target, role) == target


# --- Запрещённые переходы ---

@pytest.mark.parametrize("current,target,role", [
    # Из конечного нельзя выйти (любым role)
    (OrderStatus.DELIVERED,  OrderStatus.CANCELLED,  InitiatorRole.ADMIN),
    (OrderStatus.CANCELLED,  OrderStatus.CREATED,    InitiatorRole.SYSTEM),
    (OrderStatus.DELIVERED,  OrderStatus.CREATED,    InitiatorRole.SYSTEM),
    # Курьер не может отменять заказ
    (OrderStatus.CREATED,    OrderStatus.CANCELLED,  InitiatorRole.COURIER),
    # Клиент не может отменить после «Забран»
    (OrderStatus.PICKED_UP,  OrderStatus.CANCELLED,  InitiatorRole.CLIENT),
    (OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED,  InitiatorRole.CLIENT),
    # Партнёр не может отменить после «Забран»
    (OrderStatus.PICKED_UP,  OrderStatus.CANCELLED,  InitiatorRole.PARTNER),
    (OrderStatus.IN_TRANSIT, OrderStatus.CANCELLED,  InitiatorRole.PARTNER),
    # Через статус перепрыгивать нельзя
    (OrderStatus.CREATED,    OrderStatus.PICKED_UP,  InitiatorRole.SYSTEM),
    (OrderStatus.ASSIGNED,   OrderStatus.IN_TRANSIT, InitiatorRole.COURIER),
    (OrderStatus.CREATED,    OrderStatus.DELIVERED,  InitiatorRole.SYSTEM),
    # Backward по основному потоку нельзя
    (OrderStatus.PICKED_UP,  OrderStatus.ASSIGNED,   InitiatorRole.COURIER),
    (OrderStatus.IN_TRANSIT, OrderStatus.PICKED_UP,  InitiatorRole.COURIER),
    (OrderStatus.ASSIGNED,   OrderStatus.CREATED,    InitiatorRole.CLIENT),  # только system/admin
    # «Создан → Создан» — не переход
    (OrderStatus.CREATED,    OrderStatus.CREATED,    InitiatorRole.SYSTEM),
])
def test_forbidden_transitions(current, target, role):
    with pytest.raises(TransitionError):
        transition(current, target, role)


# --- Idempotency / чистота функции ---

def test_function_is_pure():
    """Один и тот же вход всегда даёт один и тот же выход."""
    r1 = transition(OrderStatus.CREATED, OrderStatus.ASSIGNED, InitiatorRole.SYSTEM)
    r2 = transition(OrderStatus.CREATED, OrderStatus.ASSIGNED, InitiatorRole.SYSTEM)
    assert r1 == r2 == OrderStatus.ASSIGNED


def test_enum_string_values():
    """Строковые значения статусов зафиксированы для БД и OpenAPI."""
    assert OrderStatus.CREATED.value == "created"
    assert OrderStatus.DELIVERED.value == "delivered"
    assert OrderStatus.CANCELLED.value == "cancelled"
