# Dockerfile сервиса core.
# Образ собирает приложение, ставит зависимости (без dev) и при старте
# применяет миграции, затем поднимает uvicorn.
FROM python:3.12-slim

# uv — быстрый пакетный менеджер для Python (заменяет pip/pip-tools).
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH"

WORKDIR /srv

# 1. Корневые манифесты workspace + манифест только этого сервиса.
#    uv.lock фиксирует точные версии, --package ставит зависимости только core.
COPY pyproject.toml uv.lock ./
COPY backend/core/pyproject.toml ./backend/core/
RUN uv sync --frozen --no-dev --package core

# 2. Скопировать исходники common и core/app.
COPY backend/common ./common
COPY backend/core/app ./app

# 3. Скопировать Alembic: конфиг и папку migrations/versions.
COPY backend/core/alembic.ini ./alembic.ini
COPY backend/core/alembic ./alembic

EXPOSE 8000

# 4. При старте: применить миграции, затем поднять uvicorn.
#    alembic upgrade head идемпотентен: на свежей БД создаст схему core и 6 таблиц,
#    на уже-мигрированной — ничего не сделает.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
