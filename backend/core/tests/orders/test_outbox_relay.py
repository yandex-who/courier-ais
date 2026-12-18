"""OutboxRelay (задача 7 плана работ): публикация неотправленных событий,
пометка после ack, рестарт не теряет и не дублирует.

Broker — подменный (FakePublisher): тесты проверяют сам релей, доставку
в RabbitMQ проверит e2e на живом стеке (критерий «Готово»: событие видно
в RabbitMQ management).
"""
from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import delete

from app.db import models
from app.db.session import AsyncSessionLocal
from common.event_models import EventEnvelope
from common.outbox import OutboxRelay


@pytest.fixture(autouse=True)
async def _isolate_outbox():
    """Чистый outbox до и после каждого теста: релейные тесты не используют
    фикстуру client (она чистит таблицы), поэтому изолируемся сами."""
    async with AsyncSessionLocal() as s:
        await s.execute(delete(models.OutboxEvent))
        await s.commit()
    yield
    async with AsyncSessionLocal() as s:
        await s.execute(delete(models.OutboxEvent))
        await s.commit()


class FakePublisher:
    """Подмена Publisher: собирает опубликованное, может «ломаться»."""

    def __init__(self, fail: bool = False):
        self.published: list[tuple[str, dict, str]] = []
        self.fail = fail

    async def publish_raw(self, routing_key: str, body: dict, message_id: str) -> None:
        if self.fail:
            raise ConnectionError("broker unavailable")
        self.published.append((routing_key, body, message_id))


async def _seed_events(*event_types: str) -> None:
    """Строки outbox как их пишет write_event: event_id конверта = event_id
    колонки, payload — конверт целиком (это и проверяет релей-дедуп)."""
    async with AsyncSessionLocal() as s:
        for event_type in event_types:
            envelope = EventEnvelope(event_type=event_type, producer="core", payload={})
            s.add(
                models.OutboxEvent(
                    event_id=envelope.event_id,
                    event_type=event_type,
                    payload=envelope.model_dump(mode="json"),
                )
            )
        await s.commit()


async def _outbox_rows():
    async with AsyncSessionLocal() as s:
        from sqlalchemy import select
        return list((await s.execute(
            select(models.OutboxEvent).order_by(models.OutboxEvent.id)
        )).scalars().all())


class TestOutboxRelay:
    async def test_publishes_pending_and_marks(self):
        await _seed_events("order.created", "order.status_changed")

        relay = OutboxRelay(AsyncSessionLocal, models.OutboxEvent, FakePublisher())
        published_count = await relay.run_once()

        assert published_count == 2
        rows = await _outbox_rows()
        assert all(row.published_at is not None for row in rows)

    async def test_routing_key_is_event_type_and_id_is_message_id(self):
        await _seed_events("order.created")

        fake = FakePublisher()
        relay = OutboxRelay(AsyncSessionLocal, models.OutboxEvent, fake)
        await relay.run_once()

        routing_key, body, message_id = fake.published[0]
        assert routing_key == "order.created"  # routing_key = тип события
        envelope = EventEnvelope.model_validate(body)
        assert envelope.event_type == "order.created"
        assert message_id == str(envelope.event_id)  # message_id = event_id (дедуп)

    async def test_restart_does_not_republish(self):
        """Рестарт (новый инстанс релея) не дублирует отправку: помеченные
        строки не выбираются, дубли у потребителя отсекаются по event_id."""
        await _seed_events("order.created")

        first = FakePublisher()
        await OutboxRelay(AsyncSessionLocal, models.OutboxEvent, first).run_once()
        assert len(first.published) == 1

        second = FakePublisher()  # «перезапустили контейнер»
        count = await OutboxRelay(AsyncSessionLocal, models.OutboxEvent, second).run_once()
        assert count == 0
        assert second.published == []

    async def test_broker_failure_keeps_rows_unpublished(self):
        """Брокер недоступен: событие остаётся в outbox и уйдёт позже
        (рестарт контейнера ничего не теряет)."""
        await _seed_events("order.created")

        relay = OutboxRelay(AsyncSessionLocal, models.OutboxEvent, FakePublisher(fail=True))
        with pytest.raises(ConnectionError):
            await relay.run_once()

        rows = await _outbox_rows()
        assert all(row.published_at is None for row in rows)

    async def test_empty_outbox_zero(self):
        relay = OutboxRelay(AsyncSessionLocal, models.OutboxEvent, FakePublisher())
        assert await relay.run_once() == 0


class TestRunForeverPropagation:
    """Ревью, пункт 5: ошибка брокера выходит из run_forever наружу —
    именно её ждёт внешний reconnect-цикл в _run_outbox_relay (main.py):
    лог, пауза 5 с, пересоздание подключения и publisher. Раньше ошибка
    глоталась внутри релея (log + sleep 2) и reconnect не срабатывал.
    """

    async def test_broker_failure_escapes_run_forever(self):
        """Канал умер: ConnectionError пробрасывается наружу, строки
        остаются непомеченными — уйдут после переподключения."""
        await _seed_events("order.created")

        relay = OutboxRelay(AsyncSessionLocal, models.OutboxEvent, FakePublisher(fail=True))
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(relay.run_forever(), timeout=2)

        rows = await _outbox_rows()
        assert all(row.published_at is None for row in rows)

    async def test_empty_outbox_keeps_looping_without_error(self):
        """Пустой outbox — штатный режим: цикл живёт (спит interval),
        исключений наружу не летит — reconnect не дёргается зря."""
        relay = OutboxRelay(AsyncSessionLocal, models.OutboxEvent, FakePublisher())
        with pytest.raises(asyncio.TimeoutError):  # прервали по таймауту, не ошибкой
            await asyncio.wait_for(relay.run_forever(interval=0.01), timeout=0.05)
