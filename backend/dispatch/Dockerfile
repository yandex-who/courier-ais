FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH"

WORKDIR /srv

# 1. Корневые манифесты workspace + манифест только этого сервиса.
#    uv.lock фиксирует точные версии, --package ставит зависимости только dispatch.
COPY pyproject.toml uv.lock ./
COPY backend/dispatch/pyproject.toml ./backend/dispatch/
RUN uv sync --frozen --no-dev --package courier-ais-dispatch

# 2. Исходники common и dispatch/app.
#    common — обычный пакет, отдельного pyproject.toml у него нет.
COPY backend/common ./common
COPY backend/dispatch/app ./app

# 3. Alembic: конфиг и папка миграций.
COPY backend/dispatch/alembic.ini ./alembic.ini
COPY backend/dispatch/migrations ./migrations

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
