"""
Базовый класс для всех ORM-моделей сервиса core.

Все таблицы лежат в PostgreSQL-схеме `core` (не в public).
Для этого задаём schema в MetaData и в __table_args__ каждой модели.

Исключение — тесты на SQLite (DATABASE_URL=sqlite://): у SQLite нет схем,
поэтому при sqlite-URL метаданные собираются без схемы, чтобы таблицы
создавались в main и модель работала в in-memory БД (см. tests/conftest.py).
"""
import os

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Единое имя схемы для всех таблиц core.
CORE_SCHEMA = "core"

# Тестовый режим: SQLite не поддерживает схемы — таблицы создаются в main.
# models.py берёт схему ОТСЮДА (TABLE_SCHEMA), а не напрямую из CORE_SCHEMA:
# единственная точка, где решается, с какой схемой собираться.
_TEST_SQLITE = os.environ.get("DATABASE_URL", "").startswith("sqlite")
TABLE_SCHEMA = None if _TEST_SQLITE else CORE_SCHEMA

# Соглашение по именам индексов и констрейнтов: читаемо и автогенерируемо Alembic.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей. Метаданные привязаны к схеме core
    (без схемы — только в тестах на SQLite)."""
    metadata = MetaData(
        schema=None if _TEST_SQLITE else CORE_SCHEMA,
        naming_convention=NAMING_CONVENTION,
    )
