"""
Pydantic-схемы модуля couriers (курьеры и смены).

ShiftStatus/OrderStatus берём из common.enums. Address — из common.event_models.
ID — int.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from common.enums import OrderStatus, ShiftStatus


class AvailableCourierResponse(BaseModel):
    """GET /internal/couriers/available — один кандидат автоназначения.

    Контракт dispatch (assignment/gateways.CoreCourier): courier_id —
    core.couriers.id (не users.id!); shift_status — free/busy (off не
    возвращается вовсе); active_orders — заказы в assigned/picked_up/
    in_transit; строка попадает в ответ только при active_orders <
    max_active_orders.
    """
    courier_id: int = Field(..., examples=[7])
    shift_status: ShiftStatus = Field(..., examples=[ShiftStatus.FREE])
    active_orders: int = Field(..., ge=0, examples=[1])
    max_active_orders: int = Field(..., ge=1, examples=[3])


class StartShiftResponse(BaseModel):
    """Ответ на запуск смены."""
    courier_id: int = Field(..., examples=[12])
    shift_status: ShiftStatus = Field(ShiftStatus.FREE, examples=[ShiftStatus.FREE])
    started_at: datetime


class EndShiftResponse(BaseModel):
    """Ответ на завершение смены."""
    courier_id: int = Field(..., examples=[12])
    shift_status: ShiftStatus = Field(ShiftStatus.OFF, examples=[ShiftStatus.OFF])
    ended_at: datetime


class CourierOrderResponse(BaseModel):
    """Заказ, назначенный курьеру (сокращённое представление)."""
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.ASSIGNED])
    recipient_name: str = Field(..., examples=["Иван Иванов"])
    recipient_phone: str = Field(..., examples=["+79111234567"])
    pickup_text: str = Field(..., examples=["Лиговский пр., д. 50"])
    dropoff_text: str = Field(..., examples=["Невский пр., д. 28"])
    lat: float = Field(..., examples=[59.94])
    lon: float = Field(..., examples=[30.33])


class CourierOrdersListResponse(BaseModel):
    """Список назначенных заказов курьера."""
    items: list[CourierOrderResponse]
    total: int = Field(0, examples=[0])


class UpdateOrderStatusRequest(BaseModel):
    """Курьер обновляет статус заказа (Забран / В пути / Доставлен)."""
    target_status: OrderStatus = Field(..., examples=[OrderStatus.PICKED_UP])

    @field_validator("target_status")
    @classmethod
    def _allowed_for_courier(cls, v: OrderStatus) -> OrderStatus:
        if v not in (OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED):
            raise ValueError(
                "courier can only set PICKED_UP, IN_TRANSIT or DELIVERED"
            )
        return v


class RefuseOrderRequest(BaseModel):
    """Курьер отказывается от заказа (до забора посылки)."""
    reason: str = Field(..., max_length=500, examples=["Сломалась машина"])


class UpdateLocationRequest(BaseModel):
    """Курьер передаёт свою геопозицию."""
    lat: float = Field(..., ge=-90, le=90, examples=[59.9300])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3400])
