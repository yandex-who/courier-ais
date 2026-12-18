from __future__ import annotations

import os

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.models import Base  # noqa: F401  — регистрирует модели

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://notify_user:change_me_notify@localhost:5432/courier",
)

# psycopg3 поддерживает async напрямую, поэтому +asyncpg-конвертация не нужна.
async_engine: AsyncEngine = create_async_engine(DATABASE_URL, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine, autoflush=False, autocommit=False, expire_on_commit=False, class_=AsyncSession
)


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
