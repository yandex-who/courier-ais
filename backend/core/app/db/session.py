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

_RAW_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://core_user:change_me_core@localhost:5432/courier",
)

# Тесты используют sqlite+aiosqlite; sync-движку (Alembic/скрипты) нужен
# обычный sqlite:// — нормализуем ТОЛЬКО sync-вариант, async остаётся aiosqlite.
if _RAW_DATABASE_URL.startswith("sqlite+aiosqlite"):
    DATABASE_URL = _RAW_DATABASE_URL.replace("sqlite+aiosqlite", "sqlite", 1)
else:
    DATABASE_URL = _RAW_DATABASE_URL

# async-вариант URL: psycopg -> asyncpg.
# Поддерживаем оба: если задан DATABASE_URL с psycopg, делаем async-версию.
ASYNC_DATABASE_URL = os.environ.get(
    "ASYNC_DATABASE_URL",
    _RAW_DATABASE_URL.replace("+psycopg", "+asyncpg", 1)
    if "+psycopg" in _RAW_DATABASE_URL
    else _RAW_DATABASE_URL,
)

# --- Sync engine (для Alembic и CLI-скриптов) ----------------------
if DATABASE_URL.startswith("sqlite"):
    # SQLite (тесты): in-memory БД живёт одно подключение — держим его
    # через StaticPool, иначе каждая сессия получит свою пустую БД.
    from sqlalchemy.pool import StaticPool

    engine: Engine = create_engine(
        DATABASE_URL, echo=False, future=True,
        connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
else:
    engine: Engine = create_engine(DATABASE_URL, echo=False, future=True)
SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)

# --- Async engine (для FastAPI) -------------------------------------
if ASYNC_DATABASE_URL.startswith("sqlite"):
    # Асинхронный аналог StaticPool: все async-сессии — одна и та же БД.
    from sqlalchemy.pool import StaticPool

    async_engine: AsyncEngine = create_async_engine(
        ASYNC_DATABASE_URL, echo=False, future=True,
        connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
else:
    async_engine: AsyncEngine = create_async_engine(ASYNC_DATABASE_URL, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine, autoflush=False, autocommit=False, expire_on_commit=False, class_=AsyncSession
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
        if not DATABASE_URL.startswith("sqlite"):
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS core"))
            conn.commit()
        # SQLite: схемы нет, таблицы сразу в «main».
        Base.metadata.create_all(bind=engine, checkfirst=True)
