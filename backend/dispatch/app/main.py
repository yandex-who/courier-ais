import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from common.config import LOG_LEVEL

from app.modules.assignment.api import router as assignment_router
from app.modules.routing.api import router as routing_router

from app.runtime import start_runtime
from app.db.session import AsyncSessionLocal

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.runtime = await start_runtime(AsyncSessionLocal)
    yield
    await app.state.runtime.stop()


app = FastAPI(
    title="Курьерская АИС: Диспетчеризация",
    lifespan=lifespan,
)

app.include_router(assignment_router)
app.include_router(routing_router)


@app.get("/health", tags=["service"])
def health() -> dict:
    return {"service": "dispatch", "status": "ok"}
