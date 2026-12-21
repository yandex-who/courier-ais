<h1 align="center">Курьерская АИС</h1>

<p align="center">
  Автоматизированная информационная система курьерской фирмы:<br/>
  заказы и тарифы, назначение курьеров, live-трекинг, уведомления и партнёрская API-интеграция.
</p>

<p align="center">
  <img alt="CI" src="https://github.com/yandex-who/courier-ais/actions/workflows/ci.yml/badge.svg?branch=develop" />
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" />
  <img alt="Pydantic v2" src="https://img.shields.io/badge/Pydantic-v2-E92063?style=for-the-badge&logo=pydantic&logoColor=white" />
  <img alt="PostgreSQL 16 + PostGIS" src="https://img.shields.io/badge/PostgreSQL_16-PostGIS-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" />
  <img alt="RabbitMQ" src="https://img.shields.io/badge/RabbitMQ-FF6600?style=for-the-badge&logo=rabbitmq&logoColor=white" />
  <img alt="Redis" src="https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white" />
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker_Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white" />
  <img alt="Nginx" src="https://img.shields.io/badge/Nginx-009639?style=for-the-badge&logo=nginx&logoColor=white" />
</p>
<p align="center">
  <img alt="React 19" src="https://img.shields.io/badge/React-19-61DAFB?style=for-the-badge&logo=react&logoColor=white" />
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-5.9-3178C6?style=for-the-badge&logo=typescript&logoColor=white" />
  <img alt="Vite 7" src="https://img.shields.io/badge/Vite-7-646CFF?style=for-the-badge&logo=vite&logoColor=white" />
  <img alt="Ant Design 5" src="https://img.shields.io/badge/Ant_Design-5-0170FE?style=for-the-badge&logo=antdesign&logoColor=white" />
  <img alt="Expo SDK 58" src="https://img.shields.io/badge/Expo-SDK_58-000020?style=for-the-badge&logo=expo&logoColor=white" />
  <img alt="React Native 0.88" src="https://img.shields.io/badge/React_Native-0.88-61DAFB?style=for-the-badge&logo=react&logoColor=white" />
</p>

## Содержание

- [О проекте](#о-проекте)
- [Возможности](#возможности)
- [Технологический стек](#технологический-стек)
- [Архитектура](#архитектура)
- [Структура репозитория](#структура-репозитория)
- [Быстрый старт](#быстрый-старт)
- [Конфигурация окружения](#конфигурация-окружения)
- [Документация](#документация)
- [Тесты и CI](#тесты-и-ci)
- [План развития](#план-развития)

## О проекте

**Курьерская АИС** — учебно-прикладная микросервисная система для курьерской службы. Она объединяет четыре клиентских сценария в одном продукте:

- **клиент** оформляет заказ, видит стоимость, статус и положение курьера на карте;
- **курьер** выходит на смену, получает и выполняет заказы, передаёт геопозицию;
- **администратор** модерирует заявки курьеров и партнёров, следит за проблемными заказами, переназначает и отменяет заказы, смотрит отчёты;
- **партнёр** (внешний интернет-магазин или ИС) создаёт заказы через API по ключу и получает статусы по подписанным вебхукам.

Бэкенд разбит на четыре сервиса за общим шлюзом Nginx и взаимодействует через RabbitMQ (события + outbox), PostgreSQL 16 с PostGIS и Redis. Документация по партнёрскому API — в [docs/partner-integration.md](docs/partner-integration.md).

## Возможности

### Клиент (мобильное приложение)

- регистрация и вход по JWT (access + refresh, отзыв токенов);
- создание заказа: адреса забора и доставки, параметры посылки (вес, размер S/M/L, габариты, хрупкость, комментарий), получатель;
- расчёт стоимости до подтверждения и повторная оценка маршрута;
- просмотр своих заказов, статусов, истории и ETA;
- отмена заказа до получения курьером;
- маршрут на Яндекс.Картах (запасная SVG-схема, если ключ карт не задан);
- live-положение курьера по WebSocket (`/ws/orders/{id}/position`);
- лента уведомлений в приложении и e-mail (MailHog в dev).

### Курьер (то же мобильное приложение)

- заявка на роль курьера и статус модерации;
- выход на смену и завершение смены, лимит активных заказов;
- список доступных заказов и своих активных заказов;
- смена статуса заказа: `assigned → picked_up → in_transit → delivered`, отказ от заказа;
- передача геопозиции в `tracking` (одиночные точки и пакеты до 1000 точек);
- просмотр маршрута и адресов получателя.

### Администратор (веб-панель)

- вход только для роли `admin`, дашборд с метриками и автообновлением;
- очередь модерации: заявки курьеров и партнёров, одобрение/отклонение, блокировка/разблокировка;
- поиск заказов по номеру, телефону и адресу, фильтры статуса и периода, карточка заказа с журналом, маршрутом и live-позицией;
- проблемные заказы (создан без курьера, просрочена доставка, нет свежего гео) и ручное переназначение/отмена;
- карта активных курьеров (Яндекс.Карты или SVG-схема) с обновлением каждые 10 секунд;
- отчёты за период: агрегаты и выгрузка CSV (только не тестовые заказы).

### Партнёры (внешние ИС)

- регистрация заявки и получение тестового ключа `pk_test_*` + секрета вебхука;
- перевыпуск ключа после одобрения — рабочий ключ `pk_live_*`;
- идемпотентное создание заказов по `external_id`, пакетная загрузка до 50 заказов;
- списки активных/завершённых заказов, статус по внутреннему ID или `external_id`, отмена до забора;
- настройка URL вебхука и склада по умолчанию;
- вебхуки о статусах с HMAC-SHA256-подписью, `X-Event-Id` и повторами 60/300/1800 с.

## Технологический стек

| Слой | Технологии |
|---|---|
| Бэкенд | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, `uv` workspace |
| Базы данных | PostgreSQL 16 + PostGIS (одна БД, четыре схемы: `core`, `dispatch`, `tracking`, `notify`), Redis 7 |
| Обмен сообщениями | RabbitMQ 3.13, `aio-pika`, topic-exchange `delivery.events`, outbox, DLQ |
| Геоданные | OSRM (профиль Docker Compose `routing`), Яндекс Геокодер (опционально, с кэшем) |
| Инфраструктура | Docker Compose, Nginx 1.27 (статика, reverse proxy, WebSocket, rate limit), MailHog |
| Веб-панель | React 19, TypeScript 5.9, Vite 7, Ant Design 5, react-router-dom 7, dayjs |
| Мобильное приложение | Expo SDK 58, React Native 0.88, TypeScript ~6.0, React Navigation 7, react-hook-form + zod, WebView, expo-location, expo-secure-store |
| Контракты | OpenAPI (`docs/openapi/*.json`), `openapi-typescript`, Prism mock, gitleaks |

## Архитектура

Четыре бэкенд-сервиса, у каждого своя схема БД и набор модулей. Клиенты знают только шлюз Nginx. Межсервисное общение — внутренние REST-ручки `/internal/*` (снаружи Nginx отвечает на них `404`) и события RabbitMQ.

```mermaid
flowchart LR
    subgraph Clients["Клиенты"]
        Admin["Веб-панель администратора<br/>React + Vite"]
        Mobile["Мобильное приложение<br/>Expo: клиент и курьер"]
        Partner["Партнёрская ИС<br/>X-API-Key"]
    end

    Nginx["Nginx :8088<br/>статика, прокси, rate limit 20 r/s"]

    subgraph Backend["Бэкенд"]
        Core["core<br/>identity, couriers, orders,<br/>partners, admin, reports"]
        Dispatch["dispatch<br/>assignment, routing"]
        Tracking["tracking<br/>ingest, broadcast, storage"]
        Notify["notify<br/>messaging, webhooks"]
    end

    Rabbit[("RabbitMQ<br/>delivery.events + DLQ")]
    PG[("PostgreSQL 16 + PostGIS<br/>core | dispatch | tracking | notify")]
    Redis[("Redis<br/>позиции, pub/sub, лимиты, отзывы")]
    OSRM["OSRM<br/>профиль routing"]
    Yandex["Яндекс Геокодер"]
    SMTP["MailHog / SMTP"]
    PartnerHook["Вебхук партнёра"]

    Admin --> Nginx
    Mobile --> Nginx
    Partner --> Nginx

    Nginx -->|"/v1/*, /health"| Core
    Nginx -->|"/v1/tracking/*"| Tracking
    Nginx -->|"/v1/notifications*"| Notify
    Nginx -->|"/ws/*"| Tracking

    Core --> PG
    Dispatch --> PG
    Tracking --> PG
    Notify --> PG
    Core --> Redis
    Tracking --> Redis
    Core -->|"outbox / события"| Rabbit
    Rabbit --> Dispatch
    Rabbit --> Notify
    Core -->|"POST /internal/routing/geocode"| Dispatch
    Dispatch -->|"orders, couriers"| Core
    Dispatch -->|"позиции курьеров"| Tracking
    Tracking -->|"/internal/orders/*/participant"| Core
    Notify -->|"/internal/*"| Core
    Dispatch --> OSRM
    Dispatch --> Yandex
    Notify --> SMTP
    Notify -->|"подписанный POST"| PartnerHook
```

### Оформление и жизненный цикл заказа

```mermaid
sequenceDiagram
    autonumber
    participant C as Клиент / партнёр
    participant API as core (orders)
    participant D as dispatch
    participant MQ as RabbitMQ
    participant T as tracking
    participant N as notify

    C->>API: POST /v1/orders (или /v1/partners/orders)
    API->>D: POST /internal/routing/geocode (если нет lat/lon)
    D-->>API: координаты + проверка зоны обслуживания
    API->>API: расчёт цены и запись заказа + outbox
    API-->>MQ: order.created (OutboxRelay)
    MQ-->>D: order.created / courier.shift_changed
    D->>API: GET /internal/orders/pending, /internal/couriers/available
    D->>API: POST /internal/orders/{id}/assign
    API-->>MQ: order.assigned
    MQ-->>N: order.assigned / order.status_changed
    N-->>C: уведомление в приложении, e-mail, вебхук
    C->>T: POST /v1/tracking/points/batch (JWT курьера)
    T->>T: Redis tracking:pos:{courier_id} + Pub/Sub
    T-->>C: WebSocket position (через /ws/orders/{id}/position)
```

### Шина событий

- Все события публикуются в topic-exchange `delivery.events` через таблицу outbox `core.outbox_events` (`OutboxRelay`), при ошибке брокера не теряются.
- Очереди: `dispatch.main` (`order.*`, `courier.*`), `notify.push_email` (`order.*`), `notify.webhooks` (`order.*`); у каждой есть DLQ `<queue>.dlq`.
- Потребители идемпотентны: дедупликация по `(consumer, event_id)` в таблице `processed_events`, до трёх попыток с паузой 1/2 с, затем сообщение уходит в DLQ.
- Основные события: `order.created`, `order.assigned`, `order.released`, `order.status_changed`, `order.eta_changed`, `courier.shift_changed`.

## Структура репозитория

```text
courier-ais/
├── backend/
│   ├── common/          общие контракты: события, перечисления, JWT, outbox, RabbitMQ
│   ├── core/            M1 identity, M2 couriers, M3 orders, M4 partners, M5 admin, M6 reports
│   ├── dispatch/        M7 assignment (автоназначение), M8 routing (маршруты, геокодер)
│   ├── tracking/        M9 ingest, M10 broadcast (WebSocket), M11 storage
│   └── notify/          M12 messaging (лента, push, e-mail), M13 webhooks (вебхуки)
├── admin-web/           веб-панель администратора (React + Vite + Ant Design)
├── mobile/              мобильное приложение (Expo / React Native): клиент и курьер
├── deploy/
│   ├── nginx/           конфигурация шлюза и маршрутов
│   ├── postgres/        init.sh: схемы и роли пользователей БД
│   ├── rabbitmq/        заметки по топологии
│   └── osrm/            локальный датасет OSRM (не в Git)
├── docs/
│   ├── architecture.md  архитектура, правила, матрица вызовов и событий
│   ├── partner-integration.md  руководство для партнёров: API и вебхуки
│   ├── websocket.md     протокол live-положения курьера
│   ├── openapi/         OpenAPI-схемы core, notify, tracking
│   └── release-notes/   заметки о версиях
├── scripts/             вспомогательные скрипты (экспорт OpenAPI)
├── tools/               инструменты разработки (симулятор курьера и др.)
├── docker-compose.yml   основной стек
├── docker-compose.mock-core.yml  мок core для изолированной разработки
├── .env.example         корневой шаблон окружения
└── CONTRIBUTING.md      правила ветвления и разработки
```

Подробная структура каждого сервиса описана в его README: [backend/README.md](backend/README.md), [backend/core/README.md](backend/core/README.md), [backend/dispatch/README.md](backend/dispatch/README.md), [backend/tracking/README.md](backend/tracking/README.md), [backend/notify/README.md](backend/notify/README.md), [admin-web/README.md](admin-web/README.md), [mobile/README.md](mobile/README.md).

## Быстрый старт

### Требования

- Docker Engine + Docker Compose v2;
- Node.js 22 (для веб-панели и мобильного приложения);
- `uv` и Python 3.12 — только для локального запуска бэкенда и тестов без Docker.

### Полный стек в Docker

```bash
# 1. Конфигурация окружения (файл .env в Git не попадает)
cp .env.example .env
# Обязательно замените JWT_SECRET (>= 32 символов), пароли БД и RabbitMQ
# Удобно: sed -i "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" .env

# 2. Сборка и запуск (по умолчанию HTTP_PORT=8088)
docker compose up --build -d

# 3. Проверка состояния: все сервисы должны быть healthy
docker compose ps
curl http://localhost:8088/health
```

После запуска доступны:

| Что | Адрес |
|---|---|
| API через Nginx | `http://localhost:8088/v1/...` |
| Health-check | `http://localhost:8088/health` |
| Веб-панель администратора | `http://localhost:8088/` (после `npm run build` в `admin-web/`) |
| MailHog (письма dev) | `http://localhost:8025` |
| RabbitMQ Management | `http://localhost:15672` |
| PostgreSQL | `localhost:5433` |

> Порт 8088 задаётся `HTTP_PORT` в корневом `.env`. Если вы его меняли, подставляйте свой порт вместо `8088`.

### Аккаунт администратора

```bash
cd admin-web
npm install
npm run seed:admin   # создаёт admin@example.com / Admin12345 через POST /v1/auth/register
# API_URL, ADMIN_EMAIL, ADMIN_PASSWORD, ADMIN_NAME, ADMIN_PHONE можно переопределить
```

### Веб-панель в режиме разработки

```bash
cd admin-web
npm install
npm run dev          # http://localhost:5173, прокси /v1, /ws и /health на Nginx
```

Прод-сборка кладётся в `admin-web/dist`, который Nginx раздаёт по `http://localhost:8088/`:

```bash
cd admin-web && npm run build
```

Подробности — в [admin-web/README.md](admin-web/README.md).

### Мобильное приложение

```bash
cd mobile
npm install
cp .env.example .env.local   # выбрать живой бэкенд или Prism-мок
npx expo start
```

В `mobile/.env.local` укажите адрес бэкенда (для живого режима — с портом `:8088`, для эмулятора Android — `10.0.2.2:8088`) или включите мок Prism (`EXPO_PUBLIC_USE_MOCK=true`, порт `4010`). Подробности — в [mobile/README.md](mobile/README.md).

### Профили Docker Compose

- **`routing`** — добавляет контейнер OSRM (`http://127.0.0.1:5000`) для реальных маршрутов. Требует локальный датасет `deploy/osrm/spb.osrm` (не в Git, готовится отдельно). Без OSRM `dispatch` работает в деградированном режиме и отдаёт прямые линии (`degraded=true`).
  ```bash
  docker compose --profile routing up -d
  ```
- **`mock`** — контейнер Prism с мок-сервером по `docs/openapi/core.json` на порту `4010` для мобильной разработки без бэкенда.
  ```bash
  docker compose --profile mock up -d prism
  ```

## Конфигурация окружения

Все шаблоны окружения лежат рядом с кодом и не содержат реальных секретов. Файлы `.env`, `.env.local` в Git не попадают.

| Файл-шаблон | Где используется | Что задаёт |
|---|---|---|
| [`.env.example`](.env.example) | корень, `docker compose` | пароли PostgreSQL/RabbitMQ, `JWT_SECRET`, `HTTP_PORT`, тарифы, TTL, лимиты партнёров, зона обслуживания, OSRM, SMTP/push, вебхуки |
| [`admin-web/.env.example`](admin-web/.env.example) | `admin-web/.env` | `VITE_PROXY_TARGET`, `VITE_WS_PROXY_TARGET`, `VITE_YANDEX_MAPS_API_KEY` |
| [`mobile/.env.example`](mobile/.env.example) | `mobile/.env.local` | `EXPO_PUBLIC_USE_MOCK`, `EXPO_PUBLIC_API_HOST`, `EXPO_PUBLIC_YANDEX_MAPS_KEY` |

Важно:

- `JWT_SECRET` обязателен (минимум 32 символа), без него сервисы не стартуют;
- пароли в `.env.example` — учебные заглушки, в реальном развёртывании их нужно заменить;
- дополнительные параметры каждого сервиса описаны в комментариях `.env.example` и в README сервисов.

## Документация

| Документ | Содержание |
|---|---|
| [docs/partner-integration.md](docs/partner-integration.md) | **Партнёрская интеграция**: ключи, модели данных, создание/батч/отмена заказов, вебхуки, HMAC-подпись, лимиты, примеры curl и кода |
| [docs/architecture.md](docs/architecture.md) | Архитектура сервисов, правила изоляции, матрица внутренних вызовов, события RabbitMQ, схемы БД, маршруты Nginx |
| [docs/websocket.md](docs/websocket.md) | WebSocket `/ws/orders/{order_id}/position`: авторизация, формат сообщений, коды закрытия, переподключение |
| [docs/openapi/](docs/openapi/) | OpenAPI-схемы: `core.json` (публичный API, включая партнёров), `notify.json`, `tracking.json` |
| [docs/release-notes/0.1.0.md](docs/release-notes/0.1.0.md) | Заметки о выпуске 0.1.0 |
| [backend/README.md](backend/README.md) | Бэкенд: запуск, тесты, миграции, локальная разработка |
| [backend/core/README.md](backend/core/README.md) | Ядро: эндпойнты, инварианты, модули |
| [backend/dispatch/README.md](backend/dispatch/README.md) | Диспетчеризация: назначение и маршруты |
| [backend/tracking/README.md](backend/tracking/README.md) | Трекинг: приём, Redis Pub/Sub, WebSocket |
| [backend/notify/README.md](backend/notify/README.md) | Уведомления: лента, push, e-mail, вебхуки |
| [admin-web/README.md](admin-web/README.md) | Веб-панель: возможности, запуск, переменные окружения |
| [mobile/README.md](mobile/README.md) | Мобильное приложение: режимы, карта, WebSocket, генерация типов |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Правила Git Flow, оформление веток и коммитов |

## Тесты и CI

CI настроен в [.github/workflows/ci.yml](.github/workflows/ci.yml) и запускается на `push`/`pull_request` в ветки `develop` и `main`:

- **changes** — определяет затронутые области (backend, infra, admin-web, mobile);
- **lint** — gitleaks и проверка, что `.env` не попал в репозиторий;
- **backend** — PostgreSQL + PostGIS, `uv lock --check`, `uv sync --frozen`, миграции Alembic и `pytest` для `common` и сервисов;
- **compose** — валидация `docker-compose.yml`, сборка образов, запуск стека, проверка миграций и `/health`, проверка, что `/internal/*` снаружи отдаёт `404`;
- **frontend** — `npm ci`, `tsc --noEmit`, линт/тесты/сборка `admin-web` и проверка типов `mobile`.

Локальные проверки:

```bash
# Бэкенд (из backend/core, при настроенном окружении и Postgres)
cd backend/core && pytest

# Веб-панель и мобильное приложение
cd admin-web && npm run typecheck && npm run build
cd mobile && npm run typecheck
```

## План развития

- подключить склад партнёра по умолчанию (`default_warehouse`) к `pickup`, если адрес не передан явно;
- добавить журнал доставок вебхуков, ручной повтор и отдельную ротацию `webhook_secret`;
- заменить фиксированное окно rate limit на скользящее, вынести счётчики регистрации в Redis;
- подключить реальный push-провайдер (Expo/FCM) и хранение `device_token`;
- перенести фильтрацию по периоду в админ-панели на сервер и расширить отчёты;
- добавить наблюдаемость: метрики Prometheus/Grafana, structured logs, трассировку;
- включить готовый датасет OSRM в поставку или скрипт его сборки, добавить SMS-уведомления.
