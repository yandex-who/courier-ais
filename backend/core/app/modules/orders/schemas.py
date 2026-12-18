"""
Pydantic-схемы модуля orders: запросы и ответы /v1/orders/* и /internal/*.

Address берём из common.event_models (text, lat, lon, extra) — единый контракт
для всей системы: в сохранённом заказе, событиях и ответах координаты
обязательны. Запросы создания/расчёта/изменения принимают AddressInput:
текст адреса обязателен, а lat/lon опциональны — если их нет, core получает
координаты у геокодера dispatch до записи заказа (см. orders/geocoder.py).
OrderStatus/Initiator — из common.enums. Границы полей
зеркалят мобильную форму (АК-8: вес 0,1–30 кг, размер S/M/L), чтобы плохой
ввод отсекался на сервере так же, как в клиенте.
ID — int (BigInteger autoincrement в БД).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from common.enums import Initiator, OrderStatus
from common.event_models import Address

from app.modules.orders.pricing import ParcelSize


# =====================================================================
# Вложенные модели (Parcel, Recipient — уникальны для orders)
# =====================================================================

class Parcel(BaseModel):
    """Параметры посылки. Вес — как в мобильной форме: 0,1–30 кг (АК-8)."""
    weight_kg: float = Field(..., ge=0.1, le=30, examples=[2.5])
    size: ParcelSize = Field("M", examples=["M"])
    length_cm: Optional[int] = Field(None, ge=1, le=300, examples=[30])
    width_cm: Optional[int] = Field(None, ge=1, le=300, examples=[20])
    height_cm: Optional[int] = Field(None, ge=1, le=300, examples=[15])
    fragile: bool = Field(False, examples=[False])


class Recipient(BaseModel):
    """Получатель заказа."""
    name: str = Field(..., examples=["Иван Иванов"])
    phone: str = Field(..., examples=["+79111234567"])
    email: Optional[str] = Field(None, examples=["ivan@example.com"])

    @field_validator("phone")
    @classmethod
    def _phone_format(cls, v: str) -> str:
        if not v.startswith("+7") or len(v) != 12 or not v[2:].isdigit():
            raise ValueError("phone must be +7 followed by 10 digits")
        return v


# =====================================================================
# Запросы (Request) — публичный API
# =====================================================================

class AddressInput(BaseModel):
    """Адрес в запросе (форма заказа/расчёта/правки).

    `text` обязателен; `lat`/`lon` можно не передавать — тогда core
    геокодирует адрес через dispatch (POST /internal/routing/geocode) до
    записи заказа. Если координаты пришли (карта, старый клиент, тесты) —
    используются как есть, геокодер не вызывается. Передавать только одну
    координату из пары нельзя (422).
    """
    text: str = Field(..., min_length=1, max_length=200, examples=["Лиговский пр., д. 50"])
    lat: Optional[float] = Field(None, ge=-90, le=90, examples=[59.92])
    lon: Optional[float] = Field(None, ge=-180, le=180, examples=[30.36])
    extra: Optional[str] = Field(None, max_length=100, examples=["офис 12"])

    @model_validator(mode="after")
    def _validate_coordinates(self) -> "AddressInput":
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat и lon передаются только вместе")
        return self


class CreateOrderRequest(BaseModel):
    """Создание заказа клиентом (адреса текстом; координаты — с карты или по геокодеру)."""
    pickup: AddressInput
    dropoff: AddressInput
    parcel: Parcel
    recipient: Recipient
    comment: Optional[str] = Field(None, max_length=1000, examples=["Позвонить за час"])


class UpdateOrderRequest(BaseModel):
    """Изменение заказа (PATCH) до статуса «Забран».

    Менять можно только содержимое доставки: адреса, посылку, получателя,
    комментарий. Идентификаторы, статус, источник (клиент/партнёр) — нет:
    смена состава полей заказа идёт через создание/отмену, а не через PATCH.
    Адрес без координат геокодируется так же, как при создании.
    """
    pickup: Optional[AddressInput] = None
    dropoff: Optional[AddressInput] = None
    parcel: Optional[Parcel] = None
    recipient: Optional[Recipient] = None
    comment: Optional[str] = Field(None, max_length=1000, examples=["Позвонить за час"])


class CancelOrderRequest(BaseModel):
    """Отмена заказа. Причина обязательна (план работ: «отмена с обязательной причиной»)."""
    reason: str = Field(..., min_length=1, max_length=500, examples=["Передумал"])


class QuoteRequest(BaseModel):
    """Расчёт стоимости/ETA без создания заказа (предпросмотр в мобильной форме)."""
    pickup: AddressInput
    dropoff: AddressInput
    parcel: Parcel


# =====================================================================
# Ответы (Response) — публичный API
# =====================================================================

class OrderResponse(BaseModel):
    """Полная карточка заказа. price_rub вычисляется на лету (не хранится)."""
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.CREATED])
    client_id: Optional[int] = Field(None, examples=[1])
    partner_id: Optional[int] = Field(None, examples=[5])
    external_id: Optional[str] = Field(None, examples=["SHOP-2050"])
    courier_id: Optional[int] = Field(None, examples=[12])
    pickup: Address
    dropoff: Address
    parcel: Parcel
    recipient: Recipient
    comment: Optional[str] = None
    is_test: bool = Field(False, examples=[False])
    auto_assign_disabled: bool = Field(False, examples=[False])
    price_rub: float = Field(..., ge=0, examples=[259.0])
    expected_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class OrderShortResponse(BaseModel):
    """Сокращённое представление заказа для списков."""
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    recipient_name: str = Field(..., examples=["Иван Иванов"])
    dropoff_text: str = Field(..., examples=["Невский пр., д. 28"])
    price_rub: float = Field(..., ge=0, examples=[259.0])
    created_at: datetime


class OrderListResponse(BaseModel):
    """Пагинированный список заказов."""
    items: list[OrderShortResponse]
    total: int = Field(..., examples=[0])
    page: int = Field(1, examples=[1])
    page_size: int = Field(20, examples=[20])


class OrderQuoteResponse(BaseModel):
    """Расчёт без создания заказа: цена, расстояние, запасной ETA."""
    price_rub: float = Field(..., ge=0, examples=[259.0])
    distance_km: float = Field(..., ge=0, examples=[3.2])
    eta_minutes: int = Field(..., ge=1, examples=[10])
    size: ParcelSize = Field(..., examples=["M"])


class OrderTrackResponse(BaseModel):
    """Текущее состояние заказа для отслеживания клиентом."""
    order_id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    courier_lat: Optional[float] = Field(None, examples=[59.9300])
    courier_lon: Optional[float] = Field(None, examples=[30.3400])
    eta_minutes: Optional[int] = Field(None, examples=[25])


# =====================================================================
# Контракты /internal/* (скрыты из OpenAPI; ходят внутри docker-сети)
# =====================================================================

class AssignOrderRequest(BaseModel):
    """POST /internal/orders/{id}/assign от dispatch (M7).

    initiator — system (автоназначение dispatch) или admin (ручное
    переназначение, блок 4); клиентов/курьеров/партнёров сюда не бывает.
    """
    courier_id: int = Field(..., gt=0, examples=[7])
    initiator: Initiator = Field(Initiator.SYSTEM, examples=["system"])


class AssignOrderResponse(BaseModel):
    """200 по контракту соглашения: только order_id и статус."""
    order_id: int = Field(..., examples=[15])
    status: OrderStatus = Field(..., examples=[OrderStatus.ASSIGNED])


class ConflictResponse(BaseModel):
    """409 по контракту соглашения: код, текущий статус, причина."""
    code: str = Field(..., examples=["order_not_assignable"])
    current_status: OrderStatus = Field(..., examples=[OrderStatus.ASSIGNED])
    reason: str = Field(..., examples=["Order is not in 'created' status"])


class ParticipantResponse(BaseModel):
    """GET /internal/orders/{id}/participant — проверка участника (M10, WebSocket).

    courier_id в ответе — couriers.id (тот же, что в orders.courier_id);
    «не участник» — штатный 200 с is_participant=false, не 403/404.
    """
    is_participant: bool = Field(..., examples=[True])
    courier_id: Optional[int] = Field(None, examples=[7])
    status: Optional[OrderStatus] = Field(None, examples=[OrderStatus.IN_TRANSIT])
