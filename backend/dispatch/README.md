# Сервис «Диспетчеризация»

Схема БД: `dispatch` (учётная запись `dispatch_user` видит только её).

Модули:
- `app/modules/assignment/` — M7 Автоназначение
- `app/modules/routing/` — M8 Маршруты и геокодирование

Внутри каждого модуля три слоя: `api.py` → `service.py` → `repository.py`.
Вызывать вниз можно, вверх и «через слой» — нельзя.

## Что делает сервис

- **Автоназначение (`assignment`).** Подписан на очередь `dispatch.main` (`order.*`, `courier.*`). По событиям `order.created` / `order.released` / `order.status_changed` / `courier.shift_changed` и фоновым обходом очереди запрашивает у `core` заказы в статусе `created` (`GET /internal/orders/pending`) и свободных курьеров (`GET /internal/couriers/available`), у `tracking` — свежие позиции (`GET /internal/positions/{courier_id}`), выбирает ближайшего подходящего курьера и назначает через `POST /internal/orders/{id}/assign`. Курьеры со статусом `ending` новых заказов не получают. Повторные доставки событий безопасны благодаря `dispatch.processed_events`.
- **Маршруты и геокодирование (`routing`).** Внутренние ручки `POST /internal/routing/geocode` (вызывает `core` при создании заказа без координат: Яндекс Геокодер + кэш + проверка зоны обслуживания `SERVICE_AREA_BBOX`) и `GET /internal/routing/{courier_id}` (маршрут курьера по активным заказам для админ-панели). Геометрия маршрутов и остановки хранятся в `dispatch.routes` и `dispatch.stops` (PostGIS).
- **OSRM.** При отсутствии `OSRM_URL` или недоступности OSRM (например, не запущен профиль `routing`) сервис возвращает прямые линии с `degraded=true`, не блокируя назначение заказов.

## Env

| Переменная | Назначение | Default |
|---|---|---|
| `DATABASE_URL` | PostgreSQL (схема `dispatch`) | — (compose) |
| `RABBITMQ_URL` | RabbitMQ | — (compose) |
| `REDIS_URL` | Redis | — (compose) |
| `CORE_URL` | адрес core | `http://core:8000` |
| `TRACKING_URL` | адрес tracking для позиций | `http://tracking:8000` |
| `JWT_SECRET`, `JWT_ALGORITHM` | проверка/подпись токенов | `HS256` |
| `LOG_LEVEL` | уровень логирования | `INFO` |
| `YANDEX_GEOCODER_KEY` | ключ Яндекс Геокодера; пусто — геокодирование недоступно | пусто |
| `SERVICE_AREA_BBOX` | зона обслуживания `lon1,lat1~lon2,lat2` | `27.5,58.4~36.0,61.8` |
| `OSRM_URL` | адрес OSRM (профиль `routing`) | `http://osrm:5000` в compose |
| `OSRM_TIMEOUT_SECONDS` | таймаут запроса к OSRM, с | `3.0` |

## Связанные документы

- [README проекта](../../README.md)
- [Архитектура](../../docs/architecture.md)
- [README бэкенда](../README.md)
