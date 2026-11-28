"""Общая часть migrations/env.py: у каждого сервиса своя схема и своя таблица версий.

Схемы и роли создаёт deploy/postgres/init.sh, здесь только накатываются таблицы.
"""
import os

from alembic import context
from sqlalchemy import MetaData, create_engine


def run_migrations(metadata: MetaData, schema: str) -> None:
    if context.is_offline_mode():
        raise RuntimeError("Offline-режим не поддерживается")

    def include_name(name: str | None, type_: str, parent_names: dict) -> bool:
        if type_ == "schema":
            return name == schema
        return True

    def include_object(object, name: str | None, type_: str, reflected: bool, compare_to) -> bool:
        if type_ == "table" and name == "alembic_version":
            return False
        if type_ == "table" and getattr(object, "schema", None) != schema:
            return False
        return True

    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=metadata,
            version_table_schema=schema,
            include_schemas=True,
            include_name=include_name,
            include_object=include_object,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
