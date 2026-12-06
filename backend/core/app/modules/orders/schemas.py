"""
Pydantic-схемы модуля orders.
Полное описание запросов и ответов для выгрузки OpenAPI v0.

Address берём из common.event_models (text, lat, lon, extra) — единый контракт
для всей системы. OrderStatus/Initiator — из common.enums.
ID — int (BigInteger autoincrement в БД).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from common.enums import Initiator, OrderStatus
from common.event_models import Address


# =====================================================================
# Вложенные модели (Parcel, Recipient — уникальны для orders)
# =====================================================================

class Parcel(BaseModel):
    """Параметры посылки."""
    weight_kg: float = Field(..., gt=0, examples=[2.5])
    length_cm: Optional[int] = Field(None, examples=[30])
    width_cm: Optional[int] = Field(None, examples=[20])
    height_cm: Optional[int] = Field(None, examples=[15])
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
# Запросы (Request)
# =====================================================================

class CreateOrderRequest(BaseModel):
    """Создание заказа клиентом."""
    pickup: Address
    dropoff: Address
    parcel: Parcel
    recipient: Recipient
    comment: Optional[str] = Field(None, max_length=1000, examples=["Позвонить за час"])


class CancelOrderRequest(BaseModel):
    """Отмена заказа."""
    reason: str = Field(..., min_length=1, max_length=500, examples=["Передумал"])


# =====================================================================
# Ответы (Response)
# =====================================================================

class OrderResponse(BaseModel):
    """Полная карточка заказа."""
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
    expected_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class OrderShortResponse(BaseModel):
    """Сокращённое представление заказа для списков."""
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    recipient_name: str = Field(..., examples=["Иван Иванов"])
    dropoff_text: str = Field(..., examples=["Невский пр., д. 28"])
    created_at: datetime


class OrderListResponse(BaseModel):
    """Пагинированный список заказов."""
    items: list[OrderShortResponse]
    total: int = Field(..., examples=[0])
    page: int = Field(1, examples=[1])
    page_size: int = Field(20, examples=[20])


class OrderTrackResponse(BaseModel):
    """Текущее состояние заказа для отслеживания клиентом."""
    order_id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    courier_lat: Optional[float] = Field(None, examples=[59.9300])
    courier_lon: Optional[float] = Field(None, examples=[30.3400])
    eta_minutes: Optional[int] = Field(None, examples=[25])
