# Dockerfile сервиса tracking.
# Контекст сборки — корень репозитория (см. docker-compose.yml): uv работает
# с workspace, поэтому нужны корневые pyproject.toml + uv.lock и pyproject.toml
# всех участников workspace.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH"

WORKDIR /srv

# 1. Корневые манифесты workspace + манифест только этого сервиса.
#    uv.lock фиксирует точные версии, --package ставит зависимости только tracking.
COPY pyproject.toml uv.lock ./
COPY backend/tracking/pyproject.toml ./backend/tracking/
RUN uv sync --frozen --no-dev --package courier-ais-tracking

# 2. Исходники common и tracking/app.
COPY backend/common ./common
COPY backend/tracking/app ./app

# 3. Alembic: конфиг и папка миграций.
COPY backend/tracking/alembic.ini ./alembic.ini
COPY backend/tracking/migrations ./migrations

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
