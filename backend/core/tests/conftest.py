"""Общий conftest тестов сервиса core.

Интеграционные тесты работают без Postgres: DATABASE_URL подменяется на
in-memory SQLite (aiosqlite) ДО импорта app.*. app.db.base при sqlite-URL
собирает метаданные без схемы (у SQLite их нет), а Postgres-специфичные
типы колонок (JSONB, ENUM, UUID) заменяются здесь на JSON/Text до того,
как модели впервые импортированы.

JWT_SECRET обязателен и в тестах — как и в проде. Fail-fast поведение
(нет JWT_SECRET -> приложение не стартует) проверяется отдельными тестами
через subprocess (tests/config/test_config.py).
"""
import os
import sys
import tempfile
from pathlib import Path

# --- sys.path ДО импорта тестов --------------------------------------------
# Тесты импортируют `common.*` (security, revocation, enums), который в
# монорепо лежит уровнем выше сервиса: backend/common. pytest кладёт в
# sys.path backend/core (tests/ — пакет с __init__.py), но backend — нет:
# без этой строки файлы tokens/revocation/status_machine падают на сборе
# с ModuleNotFoundError: No module named 'common'. Дублируем смысл
# `pythonpath = [".."]` из pyproject, чтобы тесты заводились любым pytest
# даже со старым/чужим pyproject.
_BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

# --- env ДО импорта приложения -------------------------------------------
# Один файл на диске: sync-движок (init_schema/Alembic) и async-движок
# (FastAPI) обязаны видеть ОДНУ и ту же БД — у sqlite :memory: каждый
# движок получает свою, поэтому тесты используют временный файл.
_TMP_DB = os.path.join(tempfile.gettempdir(), "core_tests.db")
for _stale in (_TMP_DB,):
    if os.path.exists(_stale):
        os.remove(_stale)
os.environ.setdefault("JWT_SECRET", "test-secret-0123456789abcdef0123456789abcdef")
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{_TMP_DB}")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _prepare_sqlite_models():
    """Заменить Postgres-типы на SQLite-совместимые до импорта моделей."""
    from sqlalchemy import JSON, Text
    from sqlalchemy.dialects import postgresql

    import app.db.models  # регистрирует таблицы в Base.metadata

    for table in list(app.db.models.Base.metadata.tables.values()):
        for column in table.columns:
            if isinstance(column.type, postgresql.JSONB):
                column.type = JSON()
            elif isinstance(column.type, postgresql.ENUM):
                column.type = Text()
            elif isinstance(column.type, postgresql.UUID):
                column.type = Text()

    from app.db.session import init_schema

    init_schema()


@pytest.fixture()
def client():
    """TestClient приложения: перед каждым тестом таблицы чистятся.

    Схема создаётся один раз (session-фикстура), данные изолированы
    per-test: без этого регистрация из одного теста ломает другой
    (duplicate email) и заявки к спискам/карточкам видят чужие строки.
    """
    from app.main import app
    from app.db.session import engine
    from sqlalchemy import delete

    from app.db import models

    with TestClient(app) as c:
        # Чистим в порядке FK (orders/status_history -> couriers -> users).
        with engine.connect() as conn:
            for table in (
                models.StatusHistory.__table__,
                models.Order.__table__,
                models.Courier.__table__,
                models.Partner.__table__,
                models.OutboxEvent.__table__,
                models.User.__table__,
            ):
                conn.execute(delete(table))
            conn.commit()
        yield c
