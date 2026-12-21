# Архитектура

Документ описывает устройство Курьерской АИС: состав сервисов, маршруты шлюза, межсервисные вызовы, шину событий, схему данных и правила, которые нельзя нарушать.

## Обзор

Система построена из четырёх бэкенд-сервисов и трёх клиентских интерфейсов. Клиенты обращаются только к шлюзу **Nginx**; внутренние интерфейсы `/internal/*` снаружи недоступны. Сервисы изолированы по схемам БД и общаются двумя способами: синхронные REST-вызовы `/internal/*` внутри docker-сети и асинхронные события через RabbitMQ с transactional outbox.

```mermaid
flowchart TB
    subgraph Clients["Клиенты"]
        Admin["Веб-панель администратора<br/>React + Vite"]
        Mobile["Мобильное приложение<br/>Expo: клиент и курьер"]
        Partner["Партнёрская ИС<br/>X-API-Key"]
    end

    Nginx["Nginx<br/>статика admin-web/dist<br/>прокси /v1, /ws, /health<br/>rate limit 20 r/s, /internal -> 404"]

    subgraph Services["Бэкенд (docker-compose.yml)"]
        Core["core<br/>identity, couriers, orders,<br/>partners, admin, reports"]
        Dispatch["dispatch<br/>assignment, routing"]
        Tracking["tracking<br/>ingest, broadcast, storage"]
        Notify["notify<br/>messaging, webhooks"]
    end

    subgraph Infra["Инфраструктура"]
        PG[("PostgreSQL 16 + PostGIS<br/>БД courier: схемы core, dispatch, tracking, notify")]
        Rabbit[("RabbitMQ<br/>delivery.events / DLX")]
        Redis[("Redis<br/>позиции, Pub/Sub, отзыв токенов, лимиты")]
        OSRM["OSRM (профиль routing)"]
        Mail["MailHog / SMTP"]
        Geo["Яндекс Геокодер"]
    end

    Admin --> Nginx
    Mobile --> Nginx
    Partner --> Nginx

    Nginx -->|"location /v1/, /health"| Core
    Nginx -->|"location /v1/tracking/"| Tracking
    Nginx -->|"location /v1/notifications"| Notify
    Nginx -->|"location /ws/"| Tracking

    Core --> PG
    Dispatch --> PG
    Tracking --> PG
    Notify --> PG

    Core --> Redis
    Tracking --> Redis
    Core -->|"outbox / publish"| Rabbit
    Rabbit -->|"dispatch.main"| Dispatch
    Rabbit -->|"notify.push_email, notify.webhooks"| Notify

    Dispatch -->|"POST /internal/routing/geocode"| Core
    Core -->|"POST /internal/routing/geocode"| Dispatch
    Dispatch -->|"orders, couriers"| Core
    Dispatch -->|"позиции курьеров"| Tracking
    Tracking -->|"participant check"| Core
    Notify -->|"contacts, webhook config"| Core
    Core -->|"GET /internal/positions/{id}"| Tracking

    Dispatch --> OSRM
    Dispatch --> Geo
    Notify --> Mail
    Notify -->|"подписанный вебхук"| Partner
```

## Сервисы и модули

| Сервис | Модули | Схема БД | Зона ответственности |
|---|---|---|---|
| `core` (Ядро) | `identity` (M1), `couriers` (M2), `orders` (M3), `partners` (M4), `admin` (M5), `reports` (M6) | `core` | пользователи и токены, курьеры и смены, заказы (единственный владелец изменений), партнёрский API, администрирование, отчёты |
| `dispatch` (Диспетчеризация) | `assignment` (M7), `routing` (M8) | `dispatch` | автоназначение курьеров, маршруты, геокодирование, OSRM |
| `tracking` (Трекинг) | `ingest` (M9), `broadcast` (M10), `storage` (M11) | `tracking` | приём геопозиции, Redis-состояние и Pub/Sub, WebSocket-трансляция, хранение треков |
| `notify` (Уведомления) | `messaging` (M12), `webhooks` (M13) | `notify` | лента уведомлений, push/e-mail, доставка вебхуков партнёрам |

Порт сервисов внутри docker-сети — `8000`. Наружу (на `127.0.0.1`) опубликованы отладочные порты `8000` core, `8001` dispatch, `8002` tracking; `notify` доступен только через Nginx.

## Клиенты и шлюз Nginx

- **Веб-панель** — статические файлы `admin-web/dist`, исполняются в браузере. Nginx отдаёт их по `/` (`try_files ... /index.html`) и проксирует запросы к API.
- **Мобильное приложение** — работает на телефоне, Nginx его не раздаёт; обращается к публичным `/v1/*` и `/ws/*`.
- **Партнёры** — внешние ИС, обращаются к `/v1/partners/*` по заголовку `X-API-Key` (подробно — [partner-integration.md](partner-integration.md)).
- Клиенты знают только адрес шлюза. О разбиении бэкенда на сервисы они не осведомлены.

### Маршруты Nginx (`deploy/nginx/default.conf`)

| Location | Назначение | Примечание |
|---|---|---|
| `/internal/` | возвращает `404` | внутренние ручки сервисов не публикуются наружу |
| `/v1/tracking/` | `tracking` | длиннее `/v1/`, поэтому выбирается раньше; `limit_req zone=api burst=40 nodelay` |
| `/v1/notifications` | `notify` | без завершающего слэша, иначе `GET /v1/notifications` уходит в `core`; `limit_req` |
| `/ws/` | `tracking` | WebSocket: `Upgrade`/`Connection upgrade`, `proxy_read_timeout 3600s` |
| `/v1/` | `core` | публичный API клиентов, курьеров, админа и партнёров; `limit_req` |
| `= /health` | `core` | health-check шлюза и ядра |
| `= /index.html` | статика | `Cache-Control: no-cache`, чтобы после сборки подхватывался новый бандл |
| `/` | статика `admin-web/dist` | SPA-fallback на `/index.html` |

Общий лимит `limit_req_zone ... rate=20r/s` на IP; при превышении Nginx отвечает `429` (`limit_req_status 429`).

## Поток оформления и выполнения заказа

```mermaid
sequenceDiagram
    autonumber
    participant C as Клиент / партнёр
    participant API as core (orders)
    participant D as dispatch
    participant MQ as RabbitMQ
    participant T as tracking
    participant N as notify
    participant K as Курьер (приложение)

    C->>API: POST /v1/orders (или /v1/partners/orders)
    API->>D: POST /internal/routing/geocode (если нет lat/lon)
    D-->>API: координаты / 422 address_not_geocoded
    API->>API: тариф, запись заказа + outbox_events
    API-->>MQ: order.created (OutboxRelay)
    MQ-->>D: order.created
    D->>API: GET /internal/orders/pending
    D->>API: GET /internal/couriers/available
    D->>T: GET /internal/positions/{courier_id}
    D->>API: POST /internal/orders/{id}/assign
    API-->>MQ: order.assigned
    MQ-->>N: order.assigned
    N-->>C: лента / e-mail / вебхук
    K->>API: POST /v1/couriers/orders/{id}/status
    API-->>MQ: order.status_changed
    MQ-->>N: order.status_changed
    K->>T: POST /v1/tracking/points/batch
    T->>T: Redis tracking:pos:{courier_id} + PUBLISH
    T-->>C: WebSocket /ws/orders/{id}/position
```

## Внутренние вызовы (`/internal/*`)

Все ручки скрыты из OpenAPI и доступны только внутри docker-сети. Nginx снаружи отвечает на `/internal/*` кодом `404`.

| Кто вызывает | Ручка | Назначение |
|---|---|---|
| `dispatch` → `core` | `GET /internal/orders/pending` | заказы в статусе `created`, ожидающие курьера |
| `dispatch` → `core` | `GET /internal/couriers/available` | кандидаты на смене с учётом лимита и свежести гео |
| `dispatch` → `core` | `POST /internal/orders/{id}/assign` | назначение курьера (`created → assigned`) |
| `dispatch` → `core` | `GET /internal/couriers/{id}/orders/active` | активные заказы курьера (`assigned`, `picked_up`, `in_transit`) |
| `dispatch` → `tracking` | `GET /internal/positions/{courier_id}` | свежая позиция курьера при подборе и маршрутизации |
| `core` → `dispatch` | `POST /internal/routing/geocode` | геокодирование адреса и проверка зоны обслуживания |
| `core` → `dispatch` | `GET /internal/routing/{courier_id}` | маршрут курьера для карточки администратора |
| `core` → `tracking` | `GET /internal/positions/{courier_id}` | свежая позиция курьера для `problematic`/`degraded` |
| `tracking` → `core` | `GET /internal/orders/{order_id}/participant` | проверка участника заказа при WebSocket-подключении |
| `notify` → `core` | `GET /internal/users/{user_id}/contacts` | e-mail и `device_token` получателя уведомления |
| `notify` → `core` | `GET /internal/partners/{partner_id}/webhook` | URL вебхука и секрет подписи партнёра |

Внутренние ручки не входят в `docs/openapi/core.json` (`include_in_schema=False`).

## События RabbitMQ

Топология объявляется идемпотентно `common/messaging.py::declare_topology()` при старте сервисов.

- **Exchange:** `delivery.events` (topic, durable), DLX `delivery.events.dlx` (direct, durable).
- **Очереди:**
  - `dispatch.main` — binding keys `order.*`, `courier.*` (автоназначение и пересчёт смен);
  - `notify.push_email` — `order.*` (лента, письма, push);
  - `notify.webhooks` — `order.*` (вебхуки партнёрам, только рабочие заказы с `partner_id`);
  - у каждой очереди есть DLQ `<queue>.dlq`, привязанная к DLX.
- **Outbox:** `core` пишет событие в таблицу `core.outbox_events` в одной транзакции с изменением заказа. Фоновый `OutboxRelay` публикует неотправленные строки и проставляет `published_at`; при падении брокера события копятся и уходят после восстановления.
- **Повторы и DLQ:** потребитель обрабатывает событие до 3 раз с паузами 1 и 2 секунды; после исчерпания попыток сообщение уходит в `<queue>.dlq`.
- **Идемпотентность:** каждый потребитель пишет `(consumer, event_id)` в свою таблицу `processed_events` (`ON CONFLICT DO NOTHING`) в одной транзакции с обработкой; дубликат доставки отбрасывается.

### Типы событий (`backend/common/events.py`, `event_models.py`)

| Событие | Payload (основное) | Потребители |
|---|---|---|
| `order.created` | снимок заказа, адреса, тариф, `is_test`, `partner_id` | dispatch, notify |
| `order.assigned` | заказ, `courier_id`, `courier_user_id` | notify (уведомления, вебхук `assigned`) |
| `order.released` | заказ, `previous_courier_id`, `previous_courier_user_id`, инициатор | dispatch, notify (уведомления, вебхук `created`) |
| `order.status_changed` | заказ, старый/новый статус, инициатор, `courier_user_id` | dispatch, notify |
| `order.eta_changed` | заказ, ETA | notify |
| `courier.shift_changed` | `courier_id`, статус смены/занятости | dispatch |

Подробнее о вебхуках и их отображении статусов — в [partner-integration.md](partner-integration.md).

## Схема данных

Один инстанс PostgreSQL 16 + PostGIS, одна база `courier` и четыре схемы. Скрипт `deploy/postgres/init.sh` создаёт схемы и роли, каждая роль имеет права только на свою схему.

| Схема / роль | Основные таблицы | Примечание |
|---|---|---|
| `core` / `core_user` | `users`, `couriers`, `partners`, `orders`, `status_history`, `outbox_events`, `alembic_version` | пользователи, курьеры, заказы, партнёры, история статусов, outbox |
| `dispatch` / `dispatch_user` | `routes`, `stops`, `processed_events`, `alembic_version` | геометрии маршрутов (PostGIS), остановки, дедупликация событий |
| `tracking` / `tracking_user` | `track_points` (партиционирование), `alembic_version` | точки треков с retention `TRACK_RETENTION_DAYS` |
| `notify` / `notify_user` | `notifications`, `webhook_deliveries`, `processed_events`, `alembic_version` | уведомления, доставки вебхуков, дедупликация событий |

Миграции Alembic лежат внутри каждого сервиса (`backend/<service>/alembic` или `migrations`) и применяются при старте контейнера; у каждого сервиса ровно одна голова.

### Redis

- `tracking`: ключ `tracking:pos:{courier_id}` с TTL 120 с и канал Pub/Sub `tracking:live:{courier_id}` (рассылка между инстансами WebSocket).
- `core`: отзыв токенов (`REVOCATION_REDIS_URL`) и счётчики лимитов партнёрского API (`PARTNER_REDIS_URL`). При недоступности Redis используется in-memory fallback (один инстанс).

## Правила, которые нельзя нарушать

1. **Заказ меняет только модуль `orders` сервиса `core`.** Остальные сервисы (включая `dispatch` и `admin`) просят изменения через `POST /internal/orders/{id}/assign` и другие методы `OrderService`. Если заказ уже не «Создан» — ответ `409`.
2. **Сервис ходит только в свою схему БД.** Чужие данные — через REST `/internal/...` или события. Одна база не даёт права читать чужие таблицы.
3. **Внутри сервиса три слоя:** `api.py` → `service.py` → `repository.py`. Вверх и «через слой» вызывать нельзя. Внутренние HTTP-ручки лежат в `internal_api.py` и также вызывают `service.py`.
4. **События** публикуются в обмен `delivery.events` (имена — `backend/common/events.py`) через таблицу outbox; потребители идемпотентны.
5. **`/internal/*` наружу не публикуется** — Nginx отвечает `404`.
6. **Тестовые заказы** (`is_test`) изолированы от боевых данных: не назначаются курьерам, не попадают в отчёты и не порождают вебхуков и уведомлений.
7. **`JWT_SECRET` обязателен** (≥ 32 символа, fail-fast на старте) и общий для сервисов, проверяющих токены.

## Связанные документы

- [README проекта](../README.md)
- [Партнёрская интеграция](partner-integration.md)
- [WebSocket API](websocket.md)
- [OpenAPI-схемы](openapi/core.json)
