"""Transactional Outbox: изменение заказа и запись события — в ОДНОЙ транзакции.

Core объявляет у себя таблицу:

    class OutboxEvent(Base, OutboxEventMixin):
        __tablename__ = "outbox_events"

и в сервисном слое пишет:

    async with session.begin():
        order.status = ...
        write_event(session, OutboxEvent, EventEnvelope.wrap(OrderStatusChanged(...), "core"))

Фоновый OutboxRelay забирает неопубликованные строки и отправляет их в RabbitMQ.
Доставка «минимум один раз», дубликаты безопасны: потребители идемпотентны.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import UUID, BigInteger, DateTime, String, Uuid, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from common.event_models import EventEnvelope

log = logging.getLogger(__name__)


class OutboxEventMixin:
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # event_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),default=uuid.uuid4,nullable=False)
    event_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSONB)  # конверт целиком
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def write_event(session: AsyncSession, outbox_model, envelope: EventEnvelope) -> None:
    session.add(
        outbox_model(
            event_id=envelope.event_id,
            event_type=envelope.event_type,
            payload=envelope.model_dump(mode="json"),
        )
    )


class OutboxRelay:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], outbox_model, publisher, batch_size: int = 100):
        self.session_factory = session_factory
        self.model = outbox_model
        self.publisher = publisher
        self.batch_size = batch_size

    async def run_once(self) -> int:
        m = self.model
        async with self.session_factory() as session, session.begin():
            rows = (
                await session.execute(
                    select(m)
                    .where(m.published_at.is_(None))
                    .order_by(m.id)
                    .limit(self.batch_size)
                    .with_for_update(skip_locked=True)
                )
            ).scalars().all()
            for row in rows:
                await self.publisher.publish_raw(row.event_type, row.payload, str(row.event_id))
                row.published_at = datetime.now(timezone.utc)
            return len(rows)

    async def run_forever(self, interval: float = 0.5) -> None:
        """Публиковать пока живёт задача; исключения ВЫХОДЯТ наружу.

        Ревью: раньше ошибки глотались в этом цикле (log + sleep 2) —
        внешний reconnect-цикл (см. core/app/main.py::_run_outbox_relay)
        никогда не получал управление, и при умершем без восстановления
        канале/соединении релей вечно логировал «outbox relay error» и не
        пересоздавал подключение. Теперь ошибка брокера пробрасывается
        наверх: внешний цикл логирует, спит и пересоздаёт publisher с
        каналом. Строки outbox при этом не теряются: неопубликованное
        остаётся с published_at = NULL и уйдёт после переподключения
        (дубликаты отсекаются потребителями по event_id).
        """
        while True:
            if await self.run_once() == 0:
                await asyncio.sleep(interval)


class ProcessedEventMixin:
    # таблица идемпотентности потребителя. объявляется в схеме каждого сервиса-потребителя
    consumer: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
