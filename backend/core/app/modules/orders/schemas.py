"""
Pydantic-схемы модуля orders.
Полное описание запросов и ответов для выгрузки OpenAPI v0.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.orders.status_machine import OrderStatus


# =====================================================================
# Вложенные модели (сложные поля)
# =====================================================================

class Address(BaseModel):
    """Адрес с координатами. Используется как в pickup, так и в delivery."""
    model_config = ConfigDict(populate_by_name=True)

    street: str = Field(..., examples=["Невский пр., д. 28, кв. 12"])
    city: str = Field("Санкт-Петербург", examples=["Санкт-Петербург"])
    lat: float = Field(..., ge=-90, le=90, examples=[59.9355])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3257])
    comment: Optional[str] = Field(None, examples=["Код домофона 1234"])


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
    pickup_address: Address
    delivery_address: Address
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
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.CREATED])
    pickup_address: Address
    delivery_address: Address
    parcel: Parcel
    recipient: Recipient
    courier_id: Optional[int] = Field(None, examples=[12])
    client_id: int = Field(..., examples=[1])
    partner_id: Optional[int] = Field(None, examples=[5])
    external_id: Optional[str] = Field(None, examples=["SHOP-2050"])
    is_test: bool = Field(False, examples=[False])
    created_at: datetime
    updated_at: datetime


class OrderShortResponse(BaseModel):
    """Сокращённое представление заказа для списков."""
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    recipient_name: str = Field(..., examples=["Иван Иванов"])
    delivery_address_short: str = Field(..., examples=["Невский пр., д. 28"])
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
