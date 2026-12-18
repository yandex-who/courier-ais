"""Сервис «Уведомления»: точка входа."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.session import AsyncSessionLocal
from app.modules.messaging.api import router as notifications_router
from app.modules.webhooks.api import router as webhooks_router
from app.runtime import start_runtime
from common.config import LOG_LEVEL
from common.logging_setup import setup_logging

setup_logging("notify", LOG_LEVEL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.runtime = await start_runtime(AsyncSessionLocal)
    yield
    await app.state.runtime.stop()


app = FastAPI(title="Курьерская АИС: Уведомления", lifespan=lifespan)

app.include_router(notifications_router)
app.include_router(webhooks_router)


@app.get("/health", tags=["service"])
def health() -> dict:
    return {"service": "notify", "status": "ok"}
