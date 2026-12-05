"""
Базовый класс для всех ORM-моделей схемы core.
SQLAlchemy 2.x, синхронный стиль (psycopg).
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Базовый класс для всех моделей сервиса core. Метаданные схемы `core`."""
    pass
