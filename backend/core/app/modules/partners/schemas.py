"""
Pydantic-схемы модуля partners (партнёры и API-интеграция).

Address берём из common.event_models. OrderStatus — из common.enums.
ID — int.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from common.enums import OrderStatus
from common.event_models import Address
from app.modules.orders.schemas import Parcel, Recipient


class PartnerOrderCreateRequest(BaseModel):
    """Создание одного заказа от партнёра через API."""
    external_id: str = Field(..., max_length=100, examples=["SHOP-2050"])
    pickup: Address
    dropoff: Address
    parcel: Parcel
    recipient: Recipient
    comment: Optional[str] = Field(None, max_length=1000, examples=["Осторожно, стекло"])
    is_test: bool = Field(False, examples=[False])


class PartnerBatchCreateRequest(BaseModel):
    """Пакетное создание заказов от партнёра."""
    orders: list[PartnerOrderCreateRequest] = Field(..., min_length=1, max_length=100)


class PartnerOrderResponse(BaseModel):
    """Ответ на создание заказа партнёром."""
    id: int = Field(..., examples=[2050])
    external_id: str = Field(..., examples=["SHOP-2050"])
    status: OrderStatus = Field(..., examples=[OrderStatus.CREATED])
    created_at: datetime


class PartnerBatchCreateResponse(BaseModel):
    """Ответ на пакетное создание заказов."""
    created: list[PartnerOrderResponse]
    failed: list[dict] = Field(default_factory=list, examples=[[]])
    total_created: int = Field(..., examples=[1])
    total_failed: int = Field(0, examples=[0])


class PartnerCancelRequest(BaseModel):
    """Отмена заказа партнёром."""
    reason: str = Field(..., max_length=500, examples=["Отмена клиентом магазина"])


class WebhookUpdateRequest(BaseModel):
    """Обновление URL вебхука партнёра."""
    webhook_url: str = Field(..., examples=["https://shop.example.com/webhooks/delivery"])


class WarehouseUpdateRequest(BaseModel):
    """Обновление адреса склада по умолчанию (Address из common.event_models)."""
    warehouse: Address
