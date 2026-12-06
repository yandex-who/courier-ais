"""
Базовый класс для всех ORM-моделей сервиса core.

Все таблицы лежат в PostgreSQL-схеме `core` (не в public).
Для этого задаём schema в MetaData и в __table_args__ каждой модели.
"""
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Единое имя схемы для всех таблиц core.
CORE_SCHEMA = "core"

# Соглашение по именам индексов и констрейнтов: читаемо и автогенерируемо Alembic.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей. Метаданные привязаны к схеме core."""
    metadata = MetaData(schema=CORE_SCHEMA, naming_convention=NAMING_CONVENTION)
