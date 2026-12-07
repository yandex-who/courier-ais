from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base, TRACKING_SCHEMA

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://tracking_user:change_me_tracking@localhost:5432/courier",
)

ASYNC_DATABASE_URL = os.environ.get(
    "ASYNC_DATABASE_URL",
    DATABASE_URL.replace("+psycopg", "+asyncpg", 1)
    if "+psycopg" in DATABASE_URL
    else DATABASE_URL,
)

engine: Engine = create_engine(DATABASE_URL, echo=False, future=True)
SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)

async_engine: AsyncEngine = create_async_engine(ASYNC_DATABASE_URL, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine, autoflush=False, expire_on_commit=False, class_=AsyncSession
)


def init_schema() -> None:
    from sqlalchemy import text
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS tracking"))
        conn.commit()
    Base.metadata.create_all(bind=engine, checkfirst=True)


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
