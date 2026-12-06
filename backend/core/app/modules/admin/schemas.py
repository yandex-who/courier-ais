"""
Pydantic-схемы модуля admin (администрирование).
ID — int. Локальных enum-копий нет.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class PendingCourierResponse(BaseModel):
    """Заявка курьера на модерации."""
    id: int = Field(..., examples=[12])
    user_id: int = Field(..., examples=[42])
    name: str = Field(..., examples=["Пётр Петров"])
    phone: str = Field(..., examples=["+79111234567"])
    email: str = Field(..., examples=["peter@example.com"])
    applied_at: datetime


class PendingCouriersListResponse(BaseModel):
    """Список заявок курьеров на модерации."""
    items: list[PendingCourierResponse]
    total: int = Field(0, examples=[0])


class ApproveRequest(BaseModel):
    """Одобрение заявки курьера."""
    note: Optional[str] = Field(None, max_length=500, examples=["Проверен паспорт"])


class RejectRequest(BaseModel):
    """Отклонение заявки курьера."""
    reason: str = Field(..., max_length=500, examples=["Некорректные данные"])


class ReassignRequest(BaseModel):
    """Ручное переназначение курьера администратором."""
    new_courier_id: int = Field(..., examples=[5])
    reason: str = Field(..., max_length=500, examples=["Курьер не выходит на связь"])


class BlockUserRequest(BaseModel):
    """Блокировка пользователя."""
    reason: str = Field(..., max_length=500, examples=["Нарушение правил"])


class DashboardResponse(BaseModel):
    """Сводка для дашборда администратора."""
    orders_active: int = Field(0, examples=[12])
    orders_in_transit: int = Field(0, examples=[5])
    couriers_free: int = Field(0, examples=[8])
    couriers_busy: int = Field(0, examples=[4])
    couriers_off: int = Field(0, examples=[20])
    pending_moderation: int = Field(0, examples=[2])
    problematic_orders: int = Field(0, examples=[1])
    updated_at: datetime
