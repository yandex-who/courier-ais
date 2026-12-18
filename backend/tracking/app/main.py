"""Сервис «Трекинг»: точка входа."""
from fastapi import FastAPI
import asyncio
from contextlib import asynccontextmanager

from common import config
from common.logging_setup import setup_logging
from common.messaging import connect

from app.modules.ingest.api import router as ingest_router
from app.modules.ingest.public_api import router as public_ingest_router
from app.modules.storage.api import router as storage_router
from app.modules.broadcast.api import router as ws_router, get_hub
from app.modules.broadcast.listener import run_redis_listener, run_status_listener
from app.modules.broadcast.redis_async import get_async_redis
from app.modules.storage.retention import RetentionJob, run_daily

from app.db.session import AsyncSessionLocal

setup_logging("tracking", config.LOG_LEVEL)

@asynccontextmanager
async def lifespan(app):
    hub = get_hub()
    connection = await connect(config.RABBITMQ_URL)
    tasks = [asyncio.create_task(run_redis_listener(get_async_redis(), hub)),
             asyncio.create_task(run_status_listener(connection, hub))]
    retention_task = asyncio.create_task(run_daily(RetentionJob(AsyncSessionLocal)))
    all_tasks = [*tasks, retention_task]
    try:
        yield
    finally:
        for t in all_tasks:
            t.cancel()
        await asyncio.gather(*all_tasks, return_exceptions=True)
        await connection.close()


app = FastAPI(title="Курьерская АИС: Трекинг", lifespan=lifespan)

app.include_router(ingest_router)
app.include_router(public_ingest_router)
app.include_router(storage_router)
app.include_router(ws_router)


@app.get("/health", tags=["service"])
def health() -> dict:
    return {"service": "tracking", "status": "ok"}
