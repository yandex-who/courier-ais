"""Сборка OrderSnapshot — ЕДИНСТВЕННОЕ место формирования payload заказа.

Snapshot (common.event_models.OrderSnapshot) вкладывается во все события
(order.created / assigned / released / status_changed) и раздаётся
/internal-потребителям (dispatch, tracking): потребителю не нужно ходить в
core за деталями заказа. Поэтому сборкаpayload — одна функция, а не
разбросанные по коду словари: поменял поле — поменял в одном месте
(контракт событий при этом меняется только через PR в common).

Вход — ORM-объект Order; JSONB-колонки (pickup/dropoff/parcel/recipient)
уже соответствуют Pydantic-схемам (Address из common, Parcel/Recipient из
orders.schemas), их достаём через model_validate.
"""
from __future__ import annotations

from app.db.models import Order
from common.event_models import Address, OrderSnapshot


def build_order_snapshot(order: Order) -> OrderSnapshot:
    """Снимок заказа для событий и internal-ответов.

    Поля снимка (контракт common/event_models.py):
      - source: «client», если заказ создал клиент (client_id), иначе «partner»
        (ровно один источник гарантирован CHECK-ограничением orders);
      - recipient_phone: телефон получателя из JSONB recipient;
      - остальные — прямо из колонок заказа.
    """
    return OrderSnapshot(
        order_id=order.id,
        status=order.status,
        source="client" if order.client_id is not None else "partner",
        client_id=order.client_id,
        partner_id=order.partner_id,
        external_id=order.external_id,
        courier_id=order.courier_id,
        pickup=Address.model_validate(order.pickup),
        dropoff=Address.model_validate(order.dropoff),
        recipient_phone=order.recipient.get("phone", ""),
        is_test=order.is_test,
        auto_assign_disabled=order.auto_assign_disabled,
        expected_at=order.expected_at,
        created_at=order.created_at,
    )
