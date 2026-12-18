"""Контракты событий (Pydantic) и конверт сообщения. Менять только через PR с меткой contract-change (docs/events.md)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, ClassVar, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from common.enums import Initiator, OrderStatus, ShiftStatus


class Address(BaseModel):
    text: str = Field(max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    extra: str | None = Field(default=None, max_length=100)  # подъезд, этаж


class OrderSnapshot(BaseModel):
    # снимок заказа внутри каждого события: потребителю не нужно ходить в core

    order_id: int
    status: OrderStatus
    source: Literal["client", "partner"]
    client_id: int | None = None
    partner_id: int | None = None
    external_id: str | None = None  # внешний номер заказа партнёра
    courier_id: int | None = None
    # users.id курьера, соответствующего courier_id (обратный маппинг делает
    # producer — core). Для notify: курьерские push/e-mail создаются по этому
    # полю, НЕ по courier_id (это couriers.id). None — курьер не назначен
    # или профиль не найден: тогда курьерские уведомления не создаются, ошибок нет.
    courier_user_id: int | None = None
    pickup: Address
    dropoff: Address
    recipient_phone: str
    is_test: bool = False              # тестовый ключ: не назначать, не включать в отчёты (НЭ8)
    auto_assign_disabled: bool = False  # после ручного переназначения админом (ФТ-44, НЭ7)
    expected_at: datetime | None = None
    created_at: datetime


class EventPayload(BaseModel):
    event_type: ClassVar[str]


class OrderCreated(EventPayload):
    event_type: ClassVar[str] = "order.created"
    order: OrderSnapshot


class OrderAssigned(EventPayload):
    event_type: ClassVar[str] = "order.assigned"
    order: OrderSnapshot
    courier_id: int
    initiator: Initiator


class OrderReleased(EventPayload):
    event_type: ClassVar[str] = "order.released"
    order: OrderSnapshot
    previous_courier_id: int
    # users.id снимаемого курьера (снимаемого couriers.id — previous_courier_id).
    # Для notify, как courier_user_id: None — профиль не найден, уведомление не создаётся.
    previous_courier_user_id: int | None = None
    initiator: Initiator
    reason: str | None = None


class OrderStatusChanged(EventPayload):
    event_type: ClassVar[str] = "order.status_changed"
    order: OrderSnapshot
    old_status: OrderStatus
    new_status: OrderStatus
    initiator: Initiator
    comment: str | None = None


class OrderEtaChanged(EventPayload):
    # публикует dispatch, если ожидаемое время изменилось больше чем на порог

    event_type: ClassVar[str] = "order.eta_changed"
    order_id: int
    client_id: int | None = None
    previous_eta: datetime | None = None
    new_eta: datetime


class CourierShiftChanged(EventPayload):
    event_type: ClassVar[str] = "courier.shift_changed"
    courier_id: int
    shift_status: ShiftStatus
    reason: str | None = None


EVENT_REGISTRY: dict[str, type[EventPayload]] = {
    cls.event_type: cls
    for cls in (OrderCreated, OrderAssigned, OrderReleased, OrderStatusChanged, OrderEtaChanged, CourierShiftChanged)
}



class EventEnvelope(BaseModel):
    # единый конверт любого сообщения в RabbitMQ. event_id нужен для идемпотентности потребителей

    event_id: UUID = Field(default_factory=uuid4)
    event_type: str
    version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    producer: str
    payload: dict[str, Any]

    @classmethod
    def wrap(cls, payload: EventPayload, producer: str) -> "EventEnvelope":
        return cls(event_type=payload.event_type, producer=producer, payload=payload.model_dump(mode="json"))

    def parse(self) -> EventPayload:
        model = EVENT_REGISTRY.get(self.event_type)
        if model is None:
            raise ValueError(f"Неизвестный тип события: {self.event_type}")
        return model.model_validate(self.payload)
