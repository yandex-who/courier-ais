"""
Конфигурация движка и сессий SQLAlchemy.

Два движка:
  - sync engine  — для Alembic и скриптов
  - async engine — для FastAPI (асинхронные обработчики)

Использование в repository.py:
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        ...
"""
from __future__ import annotations

import os
from collections.abc import AsyncGenerator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base, CORE_SCHEMA

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://core_user:change_me_core@localhost:5432/courier",
)

# async-вариант URL: psycopg -> asyncpg.
# Поддерживаем оба: если задан DATABASE_URL с psycopg, делаем async-версию.
ASYNC_DATABASE_URL = os.environ.get(
    "ASYNC_DATABASE_URL",
    DATABASE_URL.replace("+psycopg", "+asyncpg", 1)
    if "+psycopg" in DATABASE_URL
    else DATABASE_URL,
)

# --- Sync engine (для Alembic и CLI-скриптов) ----------------------
engine: Engine = create_engine(DATABASE_URL, echo=False, future=True)
SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)

# --- Async engine (для FastAPI) -------------------------------------
async_engine: AsyncEngine = create_async_engine(ASYNC_DATABASE_URL, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine, autoflush=False, expire_on_commit=False, class_=AsyncSession
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI-зависимость: асинхронная сессия на время одного запроса.

    Используется в api-слоях модулей:
        db: AsyncSession = Depends(get_db_session)
    """
    async with AsyncSessionLocal() as session:
        yield session


def init_schema() -> None:
    """Создать схему core, если её нет. Используется в тестах/локальном старте."""
    from sqlalchemy import text
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS core"))
        conn.commit()
    Base.metadata.create_all(bind=engine, checkfirst=True)
