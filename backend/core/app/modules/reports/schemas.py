"""
Pydantic-схемы модуля reports (M6 — отчёты по заказам).

Период — date_from/date_to (YYYY-MM-MM, date_to включительно). Все данные —
только по не-тестовым заказам (НЭ8: тестовый ключ — это проверки
интеграции, в отчёты они не попадают). Статусы — значения OrderStatus из
common.enums (created/assigned/...), без локальных копий.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class OrdersReportResponse(BaseModel):
    """Агрегированный отчёт по заказам за период.

    - by_status — число заказов по каждому статусу (созданные в периоде);
    - in_progress — created+assigned+picked_up+in_transit;
    - delivered / cancelled — из by_status для удобства фронта;
    - avg_delivery_minutes — среднее «создание → Доставлен» по
      доставленным (только «Доставлен», план М6); null, если доставленных
      в периоде нет.
    """
    date_from: date = Field(..., examples=["2026-11-01"])
    date_to: date = Field(..., examples=["2026-11-30"])
    total_orders: int = Field(0, ge=0, examples=[128])
    by_status: dict[str, int] = Field(
        default_factory=dict,
        examples=[{"created": 2, "delivered": 120, "cancelled": 6}],
    )
    in_progress: int = Field(0, ge=0, examples=[2])
    delivered: int = Field(0, ge=0, examples=[120])
    cancelled: int = Field(0, ge=0, examples=[6])
    avg_delivery_minutes: Optional[float] = Field(None, examples=[42.5])
    generated_at: datetime
