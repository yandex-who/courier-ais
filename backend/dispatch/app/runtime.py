from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
import redis.asyncio as aioredis

from common import config
from common.messaging import Publisher, connect

from app.consumers import build_consumer
from app.models import ProcessedEvent
from app.modules.assignment.gateways import CoreGateway, TrackingGateway
from app.modules.assignment.sweeper import QueueSweeper
from app.modules.assignment.workflow import AssignmentWorkflow
from app.modules.routing.recalc import RedisEtaMemory, RouteRecalculator

log = logging.getLogger(__name__)


@dataclass
class Runtime:
    connection: object
    http: httpx.AsyncClient
    redis: object
    core: CoreGateway
    tracking: TrackingGateway
    sweeper: QueueSweeper
    recalc: RouteRecalculator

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
    recalc = RouteRecalculator(core, tracking, session_factory, publisher, RedisEtaMemory(redis_client))

    consumer = build_consumer(connection, session_factory, ProcessedEvent, workflow=workflow, sweeper=sweeper, recalc=recalc)
    await consumer.start()
    log.info("dispatch runtime started")
    return Runtime(
        connection=connection,
        http=http,
        redis=redis_client,
        core=core,
        tracking=tracking,
        sweeper=sweeper,
        recalc=recalc,
    )
