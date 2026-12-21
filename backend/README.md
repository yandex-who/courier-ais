# Бэкенд: как работать

Четыре независимых сервиса: `core`, `dispatch`, `tracking`, `notify`. У каждого свой `pyproject.toml` (зависимости) и `uv.lock` (точные версии, **коммитится**). Общий код лежит в `common/`.

| Сервис | README | Назначение |
|---|---|---|
| `core` | [core/README.md](core/README.md) | пользователи, курьеры, заказы, партнёры, админ, отчёты |
| `dispatch` | [dispatch/README.md](dispatch/README.md) | автоназначение, маршруты, геокодирование |
| `tracking` | [tracking/README.md](tracking/README.md) | приём и трансляция геопозиции, хранение треков |
| `notify` | [notify/README.md](notify/README.md) | уведомления и вебхуки партнёрам |

Менеджер пакетов: [uv](https://docs.astral.sh/uv/) (установка: `pip install uv` или инструкция на сайте). Полезные документы: [архитектура](../docs/architecture.md), [партнёрская интеграция](../docs/partner-integration.md), [WebSocket API](../docs/websocket.md), [шаблон окружения](../.env.example).

## Запуск одного сервиса без Docker (для отладки)

```bash
cd backend/core
uv sync                                              # создаст .venv и поставит зависимости
PYTHONPATH=.. uv run uvicorn app.main:app --reload   # http://localhost:8000/docs
```

`PYTHONPATH=..` нужен, чтобы находился пакет `common`. В Docker он лежит рядом с `app`, там ничего задавать не надо. Для запуска сервиса вне compose понадобятся `DATABASE_URL`, `RABBITMQ_URL` (где нужен), `REDIS_URL` (где нужен) и `JWT_SECRET` — значения можно взять из корневого `.env.example`.

## Добавить зависимость

```bash
cd backend/core
uv add sqlalchemy          # обновит pyproject.toml и uv.lock
uv add --dev pytest        # зависимость только для разработки
```

Изменённые `pyproject.toml` и `uv.lock` коммитятся вместе с кодом, иначе Docker-сборка у коллег не совпадёт с вашей.

## Запуск всего бэкенда

Из корня репозитория: `docker compose up --build`. Образы собираются через `uv sync --frozen` по `uv.lock`, то есть версии одинаковые у всех. Подробности о стеке и профилях (`routing`, `mock`) — в [README проекта](../README.md).

## Тесты и линт

```bash
# тесты конкретного сервиса
cd backend/core && pytest
cd backend/dispatch && pytest
cd backend/tracking && pytest
cd backend/notify && pytest

# выгрузка OpenAPI core (из корня)
PYTHONPATH=backend uv run python scripts/export_openapi.py
```

CI (`.github/workflows/ci.yml`) дополнительно проверяет `uv lock --check`, миграции Alembic, сборку и запуск compose-стека, а также gitleaks.
