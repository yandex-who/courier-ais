# Сервис «Уведомления»

Схема БД: `notify` (учётная запись `notify_user` видит только её).

Модули:
- `app/modules/messaging/` — M12 Уведомления пользователям: лента в приложении (канал `push`), мок push-провайдера, e-mail через SMTP (MailHog в dev), API списка и отметки о прочтении.
- `app/modules/webhooks/` — M13 Вебхуки партнёрам: подписка на события заказов, постановка доставок в очередь и фоновая отправка с HMAC-подписью и повторами.

Внутри модуля: `api.py` (HTTP) → `planner.py` (событие → уведомления/вебхук) → `repository.py` (БД) и `sender.py` (фоновая доставка), `providers.py` (внешние каналы), `signing.py`/`url_policy.py` (подпись и проверка URL вебхука).

## Как работают уведомления целиком

### 1. Подписка на события RabbitMQ

Топология и контракты лежат в `backend/common`:

- `common/events.py` — очереди `notify.push_email` (`order.*`) и `notify.webhooks` (`order.*`).
- `common/messaging.py` — `declare_topology()` идемпотентно создаёт topic-exchange `delivery.events`, DLX `delivery.events.dlx`, очереди и DLQ; `BaseConsumer` — общий потребитель.
- `app/runtime.py` — в lifespan (`app/main.py`) подключается к RabbitMQ (`connect(RABBITMQ_URL)`), создаёт два `BaseConsumer`: `"notify.push_email"` и `"notify.webhooks"`, регистрирует обработчики и запускает их, а также запускает фоновые `NotificationSender` и `WebhookSender` (если `NOTIFY_SENDER_ENABLED=true`).

Итог: notify слушает `order.created`, `order.assigned`, `order.released`, `order.status_changed`, `order.eta_changed` (регистрация в `messaging/handlers.py`); модуль вебхуков подписан на `order.created`, `order.assigned`, `order.released`, `order.status_changed` (`webhooks/handlers.py`).

### 2. Парсинг, дедупликация, обработка

`BaseConsumer._on_message()` в `common/messaging.py`:

1. `EventEnvelope.model_validate_json(message.body)` — разбирает конверт события.
2. Находит handler по `envelope.event_type`; неизвестные события очереди игнорируются.
3. `_handle_once()` в одной транзакции вставляет `(consumer, event_id)` в `notify.processed_events` с `ON CONFLICT DO NOTHING`. Если строка уже была — событие считается дублем и handler не вызывается.
4. Handler в `app/modules/messaging/handlers.py` вызывает `envelope.parse()` — Pydantic-валидация payload по `common/event_models.py`, затем `planner.plan_notifications()`.
5. При ошибке handler транзакция откатывается вместе с `processed_events`, `BaseConsumer` повторяет попытку до 3 раз с паузой, затем сообщение уходит в `<queue>.dlq`.

`planner.py` превращает событие в список `Planned` (один получатель — одно логическое уведомление). Получатели — всегда `core.users.id`:

- клиент — `order.client_id`;
- назначенный курьер — `order.courier_user_id` (добавлено в `OrderSnapshot` контракта событий);
- снятый курьер — `OrderReleased.previous_courier_user_id`.

`courier_id` / `previous_courier_id` — это `core.couriers.id`, как `user_id` их использовать нельзя. Core при формировании события заполняет `*_user_id` из `core.couriers.user_id`; отдельный маппер в notify не нужен. Если событие пришло от старого producer без `*_user_id`, курьерское уведомление пропускается, клиентское продолжает работать.

Курьеру создаются уведомления:

- `order.assigned` — «Новый заказ №… Забор: …»;
- `order.released` с инициатором не `courier` (например, переназначение админом) — «Заказ №… снят с вас»;
- `order.status_changed` → `cancelled` из `assigned` / `picked_up` / `in_transit` — «Заказ №… отменён».

### 3. Запись в БД

`NotificationRepository.add_for_event()` на каждое `Planned` создаёт **две строки**: `channel='push'` и `channel='email'` в статусе `pending`. Уникальность `(event_id, user_id, channel)` + `ON CONFLICT DO NOTHING` защищает от повторной записи даже при повторной доставке события.

- `channel='push'` — это одновременно карточка для экрана приложения и будущая отправка пуша.
- `channel='email'` — только отправка письма.
- `is_read` относится к пользовательской ленте, то есть к `push`-строкам.

У строк есть состояние доставки: `status` (`pending | sending | sent | failed | skipped`), `attempts`, `next_attempt_at`, `last_error`, `sent_at`, `claimed_at`. Миграция — `b7f3a9c2d1e4`.

Строки, созданные до появления состояния доставки, миграция помечает `skipped` с `last_error='migration: pre-delivery row'`, чтобы после деплоя не разослать всю историю повторно.

### 4. Фоновая доставка

`NotificationSender` (`sender.py`) запущен в runtime (`NOTIFY_SENDER_ENABLED=true`). Раз в 2 секунды он:

1. В **короткой транзакции** забирает пачку `pending`-строк, у которых `next_attempt_at` пуст или уже наступил (`FOR UPDATE SKIP LOCKED` — несколько экземпляров notify не возьмут одну строку), и сразу коммитит: строки получают `status='sending'`, `claimed_at=now()`. Сетевые вызовы блокировок БД не держат.
2. Отправляет каждую строку отдельно и сохраняет результат **отдельной короткой транзакцией** — падение одной строки не откатывает остальные.
3. Для строки запрашивает контакты через `CoreContactsClient`: `GET {CORE_URL}/internal/users/{user_id}/contacts` (контракт `{email, device_token}`; ручка реализована в core: отдаёт e-mail пользователя и `device_token: null`, пока push-токен не хранится). В одной пачке контакты одного пользователя запрашиваются один раз.
4. `channel='push'`: если есть `device_token`, вызывает `PushProvider.send(...)`; в M12 это `LogPushProvider` (пишет в лог, в сеть не ходит). Мок не выдаёт себя за реальную доставку: такая строка получает `skipped` + `last_error='mock push provider'`, но остаётся в ленте приложения. Если токена нет — `skipped` («no device token»).
5. `channel='email'`: отправляет письмо через `SmtpEmailSender` (stdlib `smtplib` в `asyncio.to_thread`, в dev — MailHog) со стабильным `Message-ID` вида `<notification-{id}@{NOTIFY_EMAIL_DOMAIN}>`: повторная отправка после сбоя не выглядит для почтового сервера новым письмом.
6. Успех — `sent` + `sent_at`; ошибка отправки — `pending` с `next_attempt_at` (30 с, потом 60 с), после 3 попыток — `failed` + `last_error`. Нет контакта/токана/канала — `skipped`.
7. Недоступность core (`ContactsUnavailable`, в том числе 5xx/сетевая ошибка) — отдельный бюджет: 10 попыток по 60 секунд. Временная инфраструктурная ошибка не должна сжигать короткий лимит отправки.
8. Если core ответил `404` (пользователь не найден), для e-mail используется fallback-адрес `user-{id}@{NOTIFY_EMAIL_DOMAIN}` (MailHog принимает любой адрес); push-строка уходит в `skipped` из-за отсутствия токена.

Зависшие строки: если процесс упал между claim и сохранением результата, строка останется `sending`. Через `NOTIFY_SENDER_LEASE_SECONDS` (по умолчанию 300) `claim_pending()` вернёт её в `pending`, и отправка повторится.

Retention: раз в час sender удаляет `sent/failed/skipped` уведомления старше `NOTIFY_RETENTION_DAYS` (90) и записи идемпотентности старше `NOTIFY_PROCESSED_RETENTION_DAYS` (30). `0` отключает очистку соответствующей таблицы.

Важно: consumer коммитит `pending` до отправки, поэтому «запись есть» и «письмо отправлено» — разные состояния; падение процесса не теряет неотправленные уведомления.

### 5. API для приложения

Через Nginx `/v1/notifications*` проксируется в notify. Все ручки требуют `Authorization: Bearer <JWT>`, `user_id` берётся из `sub`.

| Ручка | Ответ |
|---|---|
| `GET /v1/notifications?unread=&limit=&before_id=` | `{items: [{id, order_id, type, text, created_at, is_read}], unread_count}`; только `channel='push'`, новые сверху |
| `POST /v1/notifications/{id}/read` | `204`; отмечает прочитанным; чужое/несуществующее — `404` |
| `POST /v1/notifications/read-all` | `{marked: N}` |

Для экрана приложения достаточно при открытии/обновлении и раз в 30 секунд вызывать `GET /v1/notifications` (например, `unread=true&limit=30` для проверки новых и `limit=30` для ленты); `unread_count` показывает бейдж. Для подгрузки старых — `before_id` из последнего элемента.

### 6. Каркас для реальных пушей

- `providers.PushProvider` — Protocol: `send(device_token, title, body, data)`; `data` содержит `{order_id, type, notification_id}` для перехода в приложение.
- `providers.LogPushProvider` — текущая реализация-мок: пишет в лог, а строка получает `skipped` (`mock push provider`), чтобы не выдавать мок за реальную доставку.
- `providers.make_push_provider()` читает `PUSH_PROVIDER` (сейчас `mock`); чтобы включить реальные пуши, добавить класс (Expo Push Service/FCM) и ветку в фабрике. `sender.py` и БД менять не нужно.
- Поле `device_token` в `GET /internal/users/{id}/contacts` уже есть в контракте, но core возвращает `null`, пока токен устройства негде хранить; до этого push-строки уходят в `skipped`, а экран приложения работает.

## Вебхуки партнёрам (M13)

Модуль подключён к runtime: consumer `notify.webhooks` и фоновый `WebhookSender` запускаются в `app/runtime.py`. Полное описание для партнёров — в [docs/partner-integration.md](../../docs/partner-integration.md).

1. **Событие → вебхук.** Consumer `notify.webhooks` обрабатывает `order.created`, `order.assigned`, `order.released`, `order.status_changed`. `webhooks/planner.py::plan_webhook()` оставляет только рабочие заказы партнёров (`is_test=false`, `partner_id != null`) и маппит статусы: `created`/`released` → `created`, `assigned` → `assigned`, `status_changed` → `new_status` (кроме `assigned`).
2. **Конфигурация партнёра.** `CorePartnerClient` вызывает `GET {CORE_URL}/internal/partners/{partner_id}/webhook` и получает `{url, secret}`. URL проверяется `url_policy.py::is_allowed` (только `https://` и публичные адреса; `WEBHOOK_ALLOW_PRIVATE=true` разрешает локальные только для dev).
3. **Очередь доставки.** `WebhookRepository.enqueue()` пишет строку в `notify.webhook_deliveries` (уникальность `event_id` защищает от дублей). Тело — канонизированный JSON `{"external_id", "order_id", "status", "ts"}`.
4. **Фоновая отправка.** `WebhookSender` (`sender.py`, интервал 5 с, пачка 20, `FOR UPDATE SKIP LOCKED`) берёт готовые к отправке доставки, подписывает тело `HMAC-SHA256(secret)` (`signing.py`) и шлёт POST с заголовками `Content-Type: application/json`, `X-Signature`, `X-Event-Id`, `X-Delivery-Attempt`. Редиректы не следуются, таймаут — `WEBHOOK_TIMEOUT_SECONDS` (5 с).
5. **Успех и повторы.** Любой `2xx` — `success`; ошибка/таймаут/не-`2xx` — повтор по `WEBHOOK_RETRY_DELAYS_SECONDS` (по умолчанию 60, 300, 1800 с: первая попытка + 3 повтора), затем `failed`. Недоступность core при получении конфигурации тоже расходует попытку; если URL запрещён политикой — `failed` сразу (`url_not_allowed`) без повторов. Отправка управляется тем же `NOTIFY_SENDER_ENABLED` (consumer при этом продолжает принимать события).

## Env

| Переменная | Назначение | Default |
|---|---|---|
| `DATABASE_URL` | подключение к PostgreSQL (схема `notify`) | — (compose) |
| `RABBITMQ_URL` | RabbitMQ | — (compose) |
| `CORE_URL` | адрес core для контактов и настроек вебхуков | `http://core:8000` |
| `JWT_SECRET` | обязателен: без него notify не стартует (нет небезопасного дефолта) | — |
| `JWT_ALGORITHM` | алгоритм подписи JWT | `HS256` |
| `LOG_LEVEL` | уровень логирования | `INFO` |
| `SMTP_HOST` | хост SMTP (в compose — `mailhog`) | `mailhog` в `from_env` |
| `SMTP_PORT` | порт SMTP | `1025` |
| `SMTP_FROM` | отправитель | `noreply@courier.local` |
| `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_STARTTLS` | авторизация/TLS для боевого SMTP | не заданы / `false` |
| `SMTP_SSL` | `true` — сразу TLS-соединение (`smtplib.SMTP_SSL`) для SMTP на 465 | `false` |
| `PUSH_PROVIDER` | `mock` — лог; другие значения пока не реализованы | `mock` |
| `NOTIFY_SENDER_ENABLED` | `false` — не запускать sender в этом процессе (например, API-воркер) | `true` |
| `NOTIFY_SENDER_LEASE_SECONDS` | через сколько секунд зависшие `sending`-строки возвращаются в `pending` | `300` |
| `NOTIFY_RETENTION_DAYS` | сколько дней хранить доставленные/неуспешные уведомления; `0` — не удалять | `90` |
| `NOTIFY_PROCESSED_RETENTION_DAYS` | сколько дней хранить `processed_events`; `0` — не удалять | `30` |
| `NOTIFY_EMAIL_DOMAIN` | домен fallback-адреса e-mail при 404 от core и `Message-ID` | `courier-ais.local` |
| `NOTIFY_UTC_OFFSET_HOURS` | смещение для времени в тексте ETA | `3` (МСК) |
| `WEBHOOK_RETRY_DELAYS_SECONDS` | паузы повторов доставки вебхука, секунды через запятую | `60,300,1800` |
| `WEBHOOK_TIMEOUT_SECONDS` | таймаут одной HTTP-попытки вебхука | `5` |
| `WEBHOOK_ALLOW_PRIVATE` | `true` — разрешить приватные/локальные URL вебхуков (только dev!) | `false` |

## Известные ограничения

- Для курьерских уведомлений нужны `courier_user_id` / `previous_courier_user_id` в событиях: их заполняет core из `core.couriers.user_id`. Если событие пришло от старого producer без `*_user_id`, курьерские уведомления не создаются.
- `GET /internal/users/{id}/contacts` в core реализован и отдаёт e-mail; `device_token` пока всегда `null` — хранение push-токенов не реализовано, поэтому push-строки уходят в `skipped` (лента приложения при этом работает).
- Партнёрские заказы (`client_id = null`) не уведомляются в ленту; тестовые заказы (`is_test`) пропускаются и в ленте, и в вебхуках.
- Нет журнала/ручного повтора доставок вебхуков и отдельной ротации `webhook_secret` (секрет меняется только перевыпуском ключа в core).
- OpenAPI-схема сервиса лежит в [docs/openapi/notify.json](../../docs/openapi/notify.json) (ручки `/v1/notifications` и `/health`); вебхуки — исходящие, в неё не входят.
