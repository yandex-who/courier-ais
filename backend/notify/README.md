# Сервис «Уведомления»

Схема БД: `notify` (учётная запись `notify_user` видит только её).

Модули:
- `app/modules/messaging/` — Уведомления пользователям: лента в приложении (канал `push`), мок push-провайдера, e-mail через SMTP (MailHog в dev), API списка и отметки о прочтении.
- `app/modules/webhooks/` — Вебхуки партнёрам (пока заглушка, не подключён к runtime).

Внутри модуля: `api.py` (HTTP) → `planner.py` (событие → уведомления) → `repository.py` (БД) и `sender.py` (фоновая доставка), `providers.py` (внешние каналы).

## Как работают уведомления целиком

### 1. Подписка на события RabbitMQ

Топология и контракты лежат в `backend/common`:

- `common/events.py` — `QUEUES["notify.push_email"] = ["order.*"]`: очередь notify и её binding key.
- `common/messaging.py` — `declare_topology()` идемпотентно создаёт topic-exchange `delivery.events`, DLX `delivery.events.dlx`, очереди и DLQ; `BaseConsumer` — общий потребитель.
- `app/runtime.py` — в lifespan (`app/main.py`) делает `connect(RABBITMQ_URL)`, создаёт `BaseConsumer(..., "notify.push_email", ...)`, вызывает `handlers.register(...)` и `await push_email.start()`. Именно `BaseConsumer.start()` вызывает `queues["notify.push_email"].consume(...)`.

Итог: notify слушает `order.created`, `order.assigned`, `order.released`, `order.status_changed`, `order.eta_changed` (регистрация в `handlers.py`).

### 2. Парсинг, дедупликация, обработка

`BaseConsumer._on_message()` в `common/messaging.py`:

1. `EventEnvelope.model_validate_json(message.body)` — разбирает конверт события.
2. Находит handler по `envelope.event_type`; неизвестные события очереди игнорируются.
3. `_handle_once()` в одной транзакции вставляет `(consumer="notify.push_email", event_id)` в `notify.processed_events` с `ON CONFLICT DO NOTHING`. Если строка уже была — событие считается дублем и handler не вызывается.
4. Handler в `app/modules/messaging/handlers.py` вызывает `envelope.parse()` — Pydantic-валидация payload по `common/event_models.py`, затем `planner.plan_notifications()`.
5. При ошибке handler транзакция откатывается вместе с `processed_events`, `BaseConsumer` повторяет попытку до 3 раз с паузой, затем сообщение уходит в `notify.push_email.dlq`.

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
3. Для строки запрашивает контакты через `CoreContactsClient`: `GET {CORE_URL}/internal/users/{user_id}/contacts` (ожидается `{email, device_token}`). В одной пачке контакты одного пользователя запрашиваются один раз.
4. `channel='push'`: если есть `device_token`, вызывает `PushProvider.send(...)`; в M12 это `LogPushProvider` (пишет в лог, в сеть не ходит). Мок не выдаёт себя за реальную доставку: такая строка получает `skipped` + `last_error='mock push provider'`, но остаётся в ленте приложения. Если токена нет — `skipped` («no device token»).
5. `channel='email'`: отправляет письмо через `SmtpEmailSender` (stdlib `smtplib` в `asyncio.to_thread`, в dev — MailHog) со стабильным `Message-ID` вида `<notification-{id}@{NOTIFY_EMAIL_DOMAIN}>`: повторная отправка после сбоя не выглядит для почтового сервера новым письмом.
6. Успех — `sent` + `sent_at`; ошибка отправки — `pending` с `next_attempt_at` (30 с, потом 60 с), после 3 попыток — `failed` + `last_error`. Нет контакта/токана/канала — `skipped`.
7. Недоступность core (`ContactsUnavailable`) — отдельный бюджет: 10 попыток по 60 секунд. Временная инфраструктурная ошибка не должна сжигать короткий лимит отправки.

Зависшие строки: если процесс упал между claim и сохранением результата, строка останется `sending`. Через `NOTIFY_SENDER_LEASE_SECONDS` (по умолчанию 300) `claim_pending()` вернёт её в `pending`, и отправка повторится.

Retention: раз в час sender удаляет `sent/failed/skipped` уведомления старше `NOTIFY_RETENTION_DAYS` (90) и записи идемпотентности старше `NOTIFY_PROCESSED_RETENTION_DAYS` (30). `0` отключает очистку соответствующей таблицы.

Важно: consumer коммитит `pending` до отправки, поэтому «запись есть» и «письмо отправлено» — разные состояния; падение процесса не теряет неотправленные уведомления.

В dev core ещё не отдаёт `/internal/users/{id}/contacts` (404). Чтобы e-mail не терялся, `sender.py` подставляет dev-адрес `user-{id}@courier-ais.local` (MailHog принимает любой); в проде после реализации ручки в core будет использоваться реальный e-mail. Для сквозного локального прогона есть `tools/mock_core.py`: он реализует ручку контактов и `POST /dev/users/{id}/contacts`.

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
- Токен устройства придёт из `GET /internal/users/{id}/contacts` (поле `device_token`), когда core научится его хранить/отдавать; до этого push-строки уходят в `skipped`, но экран приложения работает.

## Env

| Переменная | Назначение | Default |
|---|---|---|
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
| `NOTIFY_EMAIL_DOMAIN` | домен dev-заглушки e-mail при 404 от core | `courier-ais.local` |
| `NOTIFY_UTC_OFFSET_HOURS` | смещение для времени в тексте ETA | `3` (МСК) |
| `JWT_SECRET` | обязателен: без него notify не стартует (нет небезопасного дефолта) | — |

## Известные ограничения

- Для курьерских уведомлений нужны `courier_user_id` / `previous_courier_user_id` в событиях: их должен заполнять core из `core.couriers.user_id`. Это изменение контракта событий — при создании PR нужна пометка `contract-change`. Пока producer не заполняет поле, курьерские уведомления не создаются.
- `GET /internal/users/{id}/contacts` в core ещё нет: реальный e-mail/`device_token` не отдаются; в dev работает fallback-адрес для MailHog, а сквозной прогон можно сделать через `tools/mock_core.py`.
- Партнёрские заказы (`client_id = null`) не уведомляются; тестовые заказы (`is_test`) пропускаются.
- Модуль M13 (`webhooks`) не подключён к runtime.
- Свой OpenAPI-файл notify не выгружается: `docs/openapi/core.json` генерируется из core. Для типов мобилки нужен отдельный `docs/openapi/notify.json` или ручной тип.
