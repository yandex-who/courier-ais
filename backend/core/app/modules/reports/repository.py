"""
Слой данных модуля reports: доступ к схеме БД `core` (и только к ней).

Периодические выборки для отчёта и CSV. Все запросы фильтруют
is_test=False (НЭ8: тестовые заказы не попадают в отчёты) и период по
created_at заказа: [date_from 00:00 UTC, date_to + 1 сутки) — date_to
входит целиком.

Среднее время доставки считает OrderRepository.delivered_durations
(общий запрос orders+status_history: его использует и дашборд admin) —
модули не зависят друг от друга, только от репозитория orders.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus
from app.db.models import Order, StatusHistory


def period_bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    """Границы периода [date_from 00:00, date_to + 1 сутки) в UTC.

    bounds — aware-UTC: asyncpg не принимает naive в timestamptz, а SQLite
    хранит CURRENT_TIMESTAMP в naive-UTC и сравнивает строки согласованно
    (см. as_utc в orders/repository.py).
    """
    start = datetime(
        date_from.year, date_from.month, date_from.day, tzinfo=timezone.utc
    )
    end = datetime(
        date_to.year, date_to.month, date_to.day, tzinfo=timezone.utc
    ) + timedelta(days=1)
    return start, end


class ReportsRepository:
    """Агрегаты и выборки core.orders за период (не тестовые, НЭ8)."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def counts_by_status(
        self, date_from: date, date_to: date
    ) -> dict[str, int]:
        """Заказы, созданные в периоде, по статусам (GROUP BY одним запросом)."""
        start, end = period_bounds(date_from, date_to)
        res = await self.session.execute(
            select(Order.status, func.count())
            .where(Order.created_at >= start)
            .where(Order.created_at < end)
            .where(Order.is_test.is_(False))
            .group_by(Order.status)
        )
        counts: dict[str, int] = {}
        for status, cnt in res.all():
            key = status.value if hasattr(status, "value") else status
            counts[key] = int(cnt)
        return counts

    async def list_orders(
        self, date_from: date, date_to: date
    ) -> list[Order]:
        """Заказы периода для CSV: хронология (старые сверху), не тестовые."""
        start, end = period_bounds(date_from, date_to)
        res = await self.session.execute(
            select(Order)
            .where(Order.created_at >= start)
            .where(Order.created_at < end)
            .where(Order.is_test.is_(False))
            .order_by(Order.created_at.asc(), Order.id.asc())
        )
        return list(res.scalars().all())

    async def delivered_at_map(
        self, date_from: date, date_to: date
    ) -> dict[int, datetime]:
        """order_id → момент перехода в «Доставлен» (для колонок CSV).

        Заказы — созданные в периоде; момент доставки может выйти за
        правую границу (доставлен позже) — это нормально для отчёта.
        """
        start, end = period_bounds(date_from, date_to)
        res = await self.session.execute(
            select(StatusHistory.order_id, StatusHistory.created_at)
            .join(Order, Order.id == StatusHistory.order_id)
            .where(StatusHistory.to_status == OrderStatus.DELIVERED)
            .where(Order.created_at >= start)
            .where(Order.created_at < end)
            .where(Order.is_test.is_(False))
        )
        return {int(order_id): delivered_at for order_id, delivered_at in res.all()}
