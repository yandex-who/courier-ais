"""Alembic env.py для сервиса core.

Метаданные берутся из app.db.base.Base; импортируем все модели
через app.db.models, чтобы Alembic их увидел при autogenerate.
"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# Добавить parent (backend/) в sys.path, чтобы видеть пакеты app и common.
THIS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = THIS_DIR.parents[1]  # backend/core/.. = backend/
sys.path.insert(0, str(BACKEND_DIR))

# Импортировать Base и все модели (важно для autogenerate).
from app.db.base import Base  # noqa: E402
from app.db import models  # noqa: E402,F401  — регистрирует модели в Base.metadata
from app.db.session import DATABASE_URL  # noqa: E402

config = context.config

# Переопределить URL из окружения, если задана DATABASE_URL.
if os.environ.get("DATABASE_URL"):
    config.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
else:
    config.set_main_option("sqlalchemy.url", DATABASE_URL)

# Настроить логирование из alembic.ini, если есть конфиг.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Запуск миграций в оффлайн-режиме (генерация SQL без подключения к БД)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Запуск миграций в онлайн-режиме (с подключением к БД)."""
    # Сначала убедимся, что схема core существует.
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        # Создать схему core, если её нет.
        from sqlalchemy import text
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS core"))
        connection.commit()

        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
