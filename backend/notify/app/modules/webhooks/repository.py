"""Слой данных: доступ к схеме БД `notify` (и только к ней)."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WebhookDelivery


class WebhookRepository:
    async def enqueue(self, session: AsyncSession, *, event_id: uuid.UUID, partner_id: int, order_id: int,
                      url: str, payload: dict[str, Any]) -> bool:
        result = await session.execute(
            pg_insert(WebhookDelivery)
            .values(event_id=event_id, partner_id=partner_id, order_id=order_id, url=url, payload=payload,
                    status="pending", attempts=0, next_attempt_at=func.now())
            .on_conflict_do_nothing(index_elements=["event_id"])
        )
        return bool(result.rowcount)

    async def claim_due(self, session: AsyncSession, limit: int) -> list[WebhookDelivery]:
        stmt = (
            select(WebhookDelivery)
            .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= func.now())
            .order_by(WebhookDelivery.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list((await session.execute(stmt)).scalars().all())
