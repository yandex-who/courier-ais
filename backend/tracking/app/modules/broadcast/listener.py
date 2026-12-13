"""Фоновые слушатели tracking: новые положения из Redis pub/sub и конец заказа из RabbitMQ.

Оба работают в каждом экземпляре сервиса, поэтому при нескольких экземплярах клиент получает данные,
даже если точку приняли на другом экземпляре.
"""
from __future__ import annotations

import asyncio
import json
import logging

import aio_pika
from aio_pika import ExchangeType

from common.enums import OrderStatus
from common.events import EXCHANGE

from .hub import Hub

log = logging.getLogger(__name__)

POSITION_CHANNEL_PREFIX = "tracking:live:"
POSITION_CHANNEL_PATTERN = POSITION_CHANNEL_PREFIX + "*"
FINISHED = {OrderStatus.DELIVERED.value, OrderStatus.CANCELLED.value}


def position_channel(courier_id: int) -> str:
    return f"{POSITION_CHANNEL_PREFIX}{courier_id}"


async def run_redis_listener(redis_client, hub: Hub) -> None:
    while True:
        pubsub = redis_client.pubsub()
        try:
            await pubsub.psubscribe(POSITION_CHANNEL_PATTERN)
            async for message in pubsub.listen():
                if message.get("type") != "pmessage":
                    continue
                try:
                    courier_id = int(str(message["channel"]).rsplit(":", 1)[1])
                except (ValueError, IndexError):
                    continue
                await hub.publish_position(courier_id, message["data"])
        except asyncio.CancelledError:
            await pubsub.aclose()
            raise
        except Exception:
            log.exception("redis position listener failed, reconnecting in 2 s")
            await asyncio.sleep(2)


async def handle_status_event(body: bytes, hub: Hub) -> int:
    try:
        envelope = json.loads(body)
        payload = envelope["payload"]
        if payload["new_status"] not in FINISHED:
            return 0
        return await hub.close_order(int(payload["order"]["order_id"]))
    except (ValueError, KeyError, TypeError):
        log.warning("unreadable order.status_changed event ignored")
        return 0


async def run_status_listener(connection, hub: Hub) -> None:
    """Своя временная очередь на экземпляр: каждый экземпляр видит все события и закрывает свои сокеты."""
    channel = await connection.channel()
    exchange = await channel.declare_exchange(EXCHANGE, ExchangeType.TOPIC, durable=True)
    queue = await channel.declare_queue("", exclusive=True, auto_delete=True)
    await queue.bind(exchange, routing_key="order.status_changed")
    async with queue.iterator() as messages:
        async for message in messages:
            async with message.process(ignore_processed=True):
                await handle_status_event(message.body, hub)
