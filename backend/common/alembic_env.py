"""Общая часть migrations/env.py: у каждого сервиса своя схема и своя таблица версий.

Схемы и роли создаёт deploy/postgres/init.sh, здесь только накатываются таблицы.
"""
import os

from alembic import context
from sqlalchemy import MetaData, create_engine


def run_migrations(metadata: MetaData, schema: str) -> None:
    if context.is_offline_mode():
        raise RuntimeError("Offline-режим не поддерживается")
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=metadata,
            version_table_schema=schema,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
