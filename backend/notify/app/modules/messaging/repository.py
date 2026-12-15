from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, ProcessedEvent

from .planner import Planned


class NotificationRepository:
    async def add_for_event(self, session: AsyncSession, event_id: uuid.UUID, planned: Sequence[Planned]) -> int:
        rows = [
            {"event_id": event_id, "user_id": p.user_id, "order_id": p.order_id, "type": p.type, "channel": channel,
             "text": p.text, "status": "pending"}
            for p in planned for channel in ("push", "email")
        ]
        if not rows:
            return 0
        result = await session.execute(
            pg_insert(Notification)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_notifications_event_user_channel")
            .returning(Notification.id)
        )
        # psycopg может вернуть rowcount=-1 для INSERT ... ON CONFLICT;
        # RETURNING даёт точное число реально вставленных строк.
        return len(result.scalars().all())

    async def claim_pending(
        self,
        session: AsyncSession,
        limit: int,
        *,
        lease_seconds: int = 300,
    ) -> list[Notification]:
        """Забрать пачку pending-строк и пометить их sending.

        Вызывается в короткой транзакции: commit сразу после вызова освобождает
        FOR UPDATE-блокировки до сетевых вызовов (SMTP/HTTP). Если процесс
        упал между claim и save_result, строка останется sending и вернётся в
        pending после истечения lease.
        """
        now = datetime.now(timezone.utc)
        stale_before = now - timedelta(seconds=lease_seconds)

        # Возвращаем в очередь строки, зависшие в sending дольше lease.
        await session.execute(
            update(Notification)
            .where(
                Notification.status == "sending",
                Notification.claimed_at.is_not(None),
                Notification.claimed_at < stale_before,
            )
            .values(status="pending", claimed_at=None, next_attempt_at=None)
        )

        stmt = (
            select(Notification)
            .where(
                Notification.status == "pending",
                # next_attempt_at = NULL означает «можно отправлять сразу».
                or_(
                    Notification.next_attempt_at.is_(None),
                    Notification.next_attempt_at <= func.now(),
                ),
            )
            .order_by(Notification.id)
            .limit(limit)
            .with_for_update(skip_locked=True)  # два экземпляра сервиса не возьмут одну запись
        )
        rows = list((await session.execute(stmt)).scalars().all())
        for row in rows:
            row.status = "sending"
            row.claimed_at = now
        return rows

    async def save_result(self, session: AsyncSession, row: Notification) -> None:
        """Сохранить итог одной строки в отдельной короткой транзакции."""
        await session.merge(row)

    async def cleanup(
        self,
        session: AsyncSession,
        *,
        notification_days: int,
        processed_days: int,
    ) -> tuple[int, int]:
        """Удалить старые доставленные уведомления и записи идемпотентности."""
        now = datetime.now(timezone.utc)
        notifications_count = 0
        processed_count = 0

        if notification_days > 0:
            notification_cutoff = now - timedelta(days=notification_days)
            notifications = await session.execute(
                delete(Notification).where(
                    Notification.status.in_(("sent", "failed", "skipped")),
                    Notification.created_at < notification_cutoff,
                )
            )
            notifications_count = notifications.rowcount or 0

        if processed_days > 0:
            processed_cutoff = now - timedelta(days=processed_days)
            processed = await session.execute(
                delete(ProcessedEvent).where(ProcessedEvent.processed_at < processed_cutoff)
            )
            processed_count = processed.rowcount or 0

        return notifications_count, processed_count

    async def feed(self, session: AsyncSession, user_id: int, *, unread_only: bool, limit: int, before_id: int | None):
        stmt = select(Notification).where(Notification.user_id == user_id, Notification.channel == "push")
        if unread_only:
            stmt = stmt.where(Notification.is_read.is_(False))
        if before_id:
            stmt = stmt.where(Notification.id < before_id)
        items = (await session.execute(stmt.order_by(Notification.id.desc()).limit(limit))).scalars().all()
        unread = (await session.execute(
            select(func.count()).select_from(Notification).where(
                Notification.user_id == user_id, Notification.channel == "push", Notification.is_read.is_(False))
        )).scalar_one()
        return list(items), unread

    async def mark_read(self, session: AsyncSession, user_id: int, notification_id: int) -> bool:
        result = await session.execute(
            update(Notification)
            .where(Notification.id == notification_id, Notification.user_id == user_id, Notification.channel == "push")
            .values(is_read=True)
        )
        return bool(result.rowcount)

    async def mark_all_read(self, session: AsyncSession, user_id: int) -> int:
        result = await session.execute(
            update(Notification)
            .where(Notification.user_id == user_id, Notification.channel == "push", Notification.is_read.is_(False))
            .values(is_read=True)
        )
        return result.rowcount or 0
