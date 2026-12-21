# Сервис «Трекинг»

Схема БД: `tracking` (учётная запись `tracking_user` видит только её).

Модули:
- `app/modules/ingest/` — M9 Приём геопозиции
- `app/modules/broadcast/` — M10 Трансляция положения (WebSocket `/ws/orders/{order_id}/position`)
- `app/modules/storage/` — M11 Хранение треков и retention

Внутри каждого модуля три слоя: `api.py` → `service.py` → `repository.py`.
Вызывать вниз можно, вверх и «через слой» — нельзя.

Публичный и внутренний API разделены по файлам внутри доменного модуля `ingest`:

- `app/modules/ingest/api.py` — внутренний межсервисный API `/internal/positions` (используется core и dispatch);
- `app/modules/ingest/public_api.py` — публичные ручки приложения курьера (через Nginx по `/v1/tracking/`):
  - `POST /v1/tracking/points` — одна точка;
  - `POST /v1/tracking/points/batch` — пакет до 1000 точек.

Публичные ручки требуют JWT с ролью `courier` (401 без токена, 403 для других ролей).
`courier_id` всегда берётся из claim `courier_id` access-токена — это `core.couriers.id`,
а не `sub` (`core.users.id`); эти идентификаторы не совпадают. Если claim `courier_id`
в токене отсутствует, ручка отвечает `403`. Передавать `courier_id` в теле запроса не нужно —
лишнее поле отклоняется валидацией (`422`). Валидация координат, времени и идемпотентность
остаются в `service.py`.

WebSocket-трансляция описана в [docs/websocket.md](../../docs/websocket.md):
эндпойнт `/ws/orders/{order_id}/position` проверяет JWT и участие пользователя
в заказе через `GET /internal/orders/{order_id}/participant` сервиса core.

## Redis: состояние и live-события

После успешной вставки точки сервис делает две вещи:

- пишет последнюю позицию в ключ `tracking:pos:{courier_id}` с TTL 120 секунд;
- публикует то же JSON-сообщение в канал `tracking:live:{courier_id}`.

Формат сообщения:

```json
{"lat": 59.93, "lon": 30.34, "recorded_at": "2026-12-10T12:00:00+00:00", "order_id": 1050}
```

`PUBLISH` — это Redis Pub/Sub: сообщение получают только те, кто подписан на канал
в данный момент. Если подписчиков нет, сообщение отбрасывается и нигде не накапливается.
Поэтому WebSocket-модуль при подключении сначала отдаёт текущую позицию из
`tracking:pos:{courier_id}` (или сообщение `waiting`, если ключа нет), а затем слушает
`tracking:live:{courier_id}`. Дубликаты в БД повторно не публикуются.

## Хранение треков

Точки складываются в партиционированную таблицу `tracking.track_points`. Retention
задаётся переменной `TRACK_RETENTION_DAYS` (по умолчанию 90 дней; миграция
`0003_track_partitions` проверяет, что значение ≥ 1, а фоновая очистка
`app/modules/storage/retention.py` удаляет устаревшие партиции).

Публичного REST для чтения истории треков пока нет: наружу отдаётся только живой поток
по WebSocket и внутренние ручки `/internal/positions` для сервисов.

## Env

| Переменная | Назначение | Default |
|---|---|---|
| `DATABASE_URL` | подключение к PostgreSQL (схема `tracking`) | — (compose) |
| `RABBITMQ_URL` | RabbitMQ (топология и события) | — (compose) |
| `REDIS_URL` | Redis позиций и Pub/Sub | `redis://redis:6379/1` в compose |
| `CORE_URL` | адрес core для проверки участника WebSocket | `http://core:8000` |
| `JWT_SECRET` | секрет проверки access-токенов (обязателен) | — |
| `JWT_ALGORITHM` | алгоритм подписи JWT | `HS256` |
| `LOG_LEVEL` | уровень логирования | `INFO` |
| `TRACK_RETENTION_DAYS` | срок хранения точек треков, дней | `90` |

## Связанные документы

- [README проекта](../../README.md)
- [Архитектура](../../docs/architecture.md)
- [WebSocket API](../../docs/websocket.md)
- [OpenAPI-схема](../../docs/openapi/tracking.json)
