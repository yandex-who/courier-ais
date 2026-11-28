from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, IncomingMessage, Message
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from common.event_models import EventEnvelope
from common.events import DLX, EXCHANGE, QUEUES

log = logging.getLogger(__name__)

Handler = Callable[[EventEnvelope, AsyncSession], Awaitable[None]]


async def connect(url: str) -> aio_pika.abc.AbstractRobustConnection:
    return await aio_pika.connect_robust(url)


async def declare_topology(channel):
    """Идемпотентно объявляет exchange, очереди и DLQ. Безопасно вызывать из любого сервиса."""
    exchange = await channel.declare_exchange(EXCHANGE, ExchangeType.TOPIC, durable=True)
    dlx = await channel.declare_exchange(DLX, ExchangeType.DIRECT, durable=True)
    queues = {}
    for name, keys in QUEUES.items():
        dlq = await channel.declare_queue(f"{name}.dlq", durable=True)
        await dlq.bind(dlx, routing_key=name)
        queue = await channel.declare_queue(
            name,
            durable=True,
            arguments={"x-dead-letter-exchange": DLX, "x-dead-letter-routing-key": name},
        )
        for key in keys:
            await queue.bind(exchange, routing_key=key)
        queues[name] = queue
    return exchange, queues


class Publisher:
    def __init__(self, connection) -> None:
        self.connection = connection
        self.channel = None
        self.exchange = None

    async def start(self) -> None:
        self.channel = await self.connection.channel(publisher_confirms=True)
        self.exchange, _ = await declare_topology(self.channel)

    async def publish(self, envelope: EventEnvelope) -> None:
        await self.publish_raw(envelope.event_type, envelope.model_dump(mode="json"), str(envelope.event_id))

    async def publish_raw(self, routing_key: str, body: dict, message_id: str) -> None:
        message = Message(
            body=json.dumps(body, ensure_ascii=False).encode(),
            content_type="application/json",
            delivery_mode=DeliveryMode.PERSISTENT,
            message_id=message_id,
        )
        await self.exchange.publish(message, routing_key=routing_key)


class BaseConsumer:
    """Потребитель одной очереди.

    * Идемпотентность: (consumer, event_id) записывается в processed_events в той же
      транзакции, что и работа обработчика. Повторная доставка пропускается.
    * Повторы: до max_attempts раз с нарастающей паузой, затем сообщение уходит в DLQ.
    """

    def __init__(
        self,
        connection,
        queue_name: str,
        session_factory: async_sessionmaker[AsyncSession],
        processed_model,
        max_attempts: int = 3,
        base_delay: float = 1.0,
        prefetch: int = 10,
    ) -> None:
        self.connection = connection
        self.queue_name = queue_name
        self.session_factory = session_factory
        self.processed_model = processed_model
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.prefetch = prefetch
        self.handlers: dict[str, Handler] = {}
        self.channel = None

    def on(self, event_type: str):
        def decorator(fn: Handler) -> Handler:
            self.handlers[event_type] = fn
            return fn

        return decorator

    async def start(self) -> None:
        self.channel = await self.connection.channel()
        await self.channel.set_qos(prefetch_count=self.prefetch)
        _, queues = await declare_topology(self.channel)
        await queues[self.queue_name].consume(self._on_message)
        log.info("consumer started: %s", self.queue_name)

    async def _on_message(self, message: IncomingMessage) -> None:
        try:
            async with message.process(requeue=False):  # при исключении -> reject -> DLQ
                envelope = EventEnvelope.model_validate_json(message.body)
                handler = self.handlers.get(envelope.event_type)
                if handler is None:
                    return  # это событие данному потребителю не нужно
                await self._run_with_retries(envelope, handler)
        except Exception:
            log.exception("message rejected to DLQ (%s)", self.queue_name)

    async def _run_with_retries(self, envelope: EventEnvelope, handler: Handler) -> None:
        for attempt in range(1, self.max_attempts + 1):
            try:
                await self._handle_once(envelope, handler)
                return
            except Exception:
                log.warning("attempt %s/%s failed for %s", attempt, self.max_attempts, envelope.event_id, exc_info=True)
                if attempt == self.max_attempts:
                    raise
                await asyncio.sleep(self.base_delay * 2 ** (attempt - 1))

    async def _handle_once(self, envelope: EventEnvelope, handler: Handler) -> None:
        model = self.processed_model
        async with self.session_factory() as session, session.begin():
            result = await session.execute(
                pg_insert(model)
                .values(consumer=self.queue_name, event_id=envelope.event_id)
                .on_conflict_do_nothing()
                .returning(model.event_id)
            )
            if result.scalar_one_or_none() is None:
                log.info("duplicate event %s skipped", envelope.event_id)
                return
            await handler(envelope, session)
