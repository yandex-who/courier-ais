"""
Конфигурация движка и сессии SQLAlchemy (синхронный psycopg).

Использование в repository.py:
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        ...
"""
from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://core_user:change_me_core@localhost:5432/courier",
)

# echo=False в проде; для отладки SQL — True.
engine: Engine = create_engine(DATABASE_URL, echo=False, future=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_schema() -> None:
    """Создать схему core, если её нет. Используется в тестах/локальном старте."""
    from sqlalchemy import text
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS core"))
        conn.commit()
    Base.metadata.create_all(bind=engine, checkfirst=True)
