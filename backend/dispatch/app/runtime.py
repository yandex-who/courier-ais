from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx
import redis.asyncio as aioredis

from common import config
from common.messaging import Publisher, connect

from app.consumers import build_consumer
from app.models import ProcessedEvent
from app.modules.assignment.gateways import CoreGateway, TrackingGateway
from app.modules.assignment.sweeper import QueueSweeper
from app.modules.assignment.workflow import AssignmentWorkflow

log = logging.getLogger(__name__)


class Recalculator(Protocol):
    """Интерфейс пересчёта маршрута. Реализация появится в M8."""

    def request(self, courier_id: int) -> None: ...

    async def stop(self) -> None: ...


class NoopRecalculator:
    """Заглушка M8: события assignment работают, маршруты пока не пересчитываются."""

    def request(self, courier_id: int) -> None:
        log.debug("route recalculation skipped: courier=%s (M8 not implemented)", courier_id)

    async def stop(self) -> None:
        return None


@dataclass
class Runtime:
    connection: object
    http: httpx.AsyncClient
    redis: object
    sweeper: QueueSweeper
    recalc: Recalculator

    async def stop(self) -> None:
        await self.sweeper.stop()
        await self.recalc.stop()
        await self.connection.close()
        await self.http.aclose()
        await self.redis.aclose()


async def start_runtime(session_factory) -> Runtime:
    http = httpx.AsyncClient(timeout=httpx.Timeout(3.0))
    core, tracking = CoreGateway(http), TrackingGateway(http)

    connection = await connect(config.RABBITMQ_URL)
    publisher = Publisher(connection)
    await publisher.start()

    redis_client = aioredis.Redis.from_url(config.REDIS_URL, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)

    workflow = AssignmentWorkflow(core, tracking)
    sweeper = QueueSweeper(workflow)
    sweeper.start()
    # TODO(M8): заменить на RouteRecalculator(core, tracking, session_factory, publisher, RedisEtaMemory(redis_client)).
    # Пока маршрутов нет, assignment-flow должен работать без пересчёта.
    recalc: Recalculator = NoopRecalculator()

    consumer = build_consumer(connection, session_factory, ProcessedEvent, workflow=workflow, sweeper=sweeper, recalc=recalc)
    await consumer.start()
    log.info("dispatch runtime started")
    return Runtime(connection, http, redis_client, sweeper, recalc)
