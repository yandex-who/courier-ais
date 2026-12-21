# Сервис «Ядро» (core)

Схема БД: `core` (учётная запись `core_user` видит только её).

Модули:
- `app/modules/identity/` — M1 Идентификация и доступ
- `app/modules/couriers/` — M2 Курьеры и смены
- `app/modules/orders/` — M3 Заказы (единственный, кто меняет заказ)
- `app/modules/partners/` — M4 Партнёры и API-интеграция
- `app/modules/admin/` — M5 Администрирование
- `app/modules/reports/` — M6 Отчётность

Внутри каждого модуля три слоя: `api.py` → `service.py` → `repository.py`.
Вызывать вниз можно, вверх и «через слой» — нельзя.

Модули admin (M5) и reports (M6) реальны (заглушек нет); partners (M4)
тоже реален (задачи 14–15): ключи, идемпотентность, батч, перевыпуск —
см. ниже. Заглушек в сервисе больше нет.

## Модуль admin (M5: задачи 12–13)

**Все эндпойнты — только роль `admin`** (без токена — 401, не админу — 403;
общая проверка роли — `app/dependencies.py::get_current_admin`).

| Эндпойнт | Что делает |
|---|---|
| `GET /v1/admin/couriers/pending` | заявки: `users` role=courier в `pending` («Ожидает подтверждения», профиль уже создан регистрацией) + легаси-заявки `active` без профиля (созданы до правки регистрации); идентификатор заявки — `users.id` |
| `POST /v1/admin/couriers/{user_id}/approve` | `users.status` → `active` (профиль есть у новой заявки; легаси — создаётся); 409 `already_approved`/`invalid_user_status` |
| `POST /v1/admin/couriers/{user_id}/reject` | `users.status='rejected'` + удаление созданного регистрацией профиля; причина — в лог (контракта события модерации нет) |
| `GET /v1/admin/partners/pending` | партнёры в `pending` |
| `POST /v1/admin/partners/{id}/approve|reject|block|unblock` | статусы `pending→active`, `pending→rejected`, `active→blocked`, `blocked→active`; ключи (Тестовый→Рабочий) — зона M4 |
| `POST /v1/admin/users/{user_id}/block` | `users.status='blocked'` ОДНОЙ транзакцией со снятием заказов курьера: все `assigned` → `created` + `order.released` (initiator=admin, notify шлёт клиентам «заказ снят»); `picked_up/in_transit` остаются за курьером; админа блокировать нельзя (409); идемпотентно |
| `POST /v1/admin/users/{user_id}/unblock` | `blocked → active` (rejected реанимировать нельзя — модерация через заявки) |
| `POST /v1/admin/orders/{order_id}/reassign` | ручное переназначение (мутация — в `OrderService`, см. ниже): `created` → назначение; `assigned` → снятие (`order.released`) + назначение (`order.assigned`), оба initiator=admin; после операции `auto_assign_disabled=true` (ФТ-44); контракт ошибок как у `/internal assign` (404/409 `courier_off_shift`, `courier_limit_reached`, `same_courier`, `order_not_reassignable`) |
| `GET /v1/admin/orders/problematic` | проблемные (не тестовые, НЭ8) с кодами причин: `no_courier` («Создан» > `PROBLEM_CREATED_MINUTES` без курьера), `expected_at_overdue`, `no_courier_geo` (нет свежей точки в tracking; недоступность tracking — не 500) |
| `GET /v1/admin/orders?q=&status=&page=` | поиск по номеру/телефону получателя или клиента/адресам (ILIKE, JSONB `->>`); тестовые включаются — операционный инструмент |
| `GET /v1/admin/orders/{order_id}/history` | журнал переходов для карточки (AntD Timeline) |
| `GET /v1/admin/dashboard` | метрики: активные/в пути/доставленные (не тестовые), курьеры free/busy/off (только «Активные»), `pending_moderation` (заявки курьеров+партнёров), `problematic_orders`, `avg_delivery_minutes` (только по «Доставлен», журнал: момент перехода − created_at) |

Отмена админом — `POST /v1/orders/{id}/cancel` (модуль orders уже допускает
роль admin на любом статусе, кроме «Доставлен»): дубля в admin нет.

Инвариант «заказ меняет только orders» сохранён: переназначение и снятие
при блокировке живут в `app/modules/orders/service.py`
(`reassign_order`, `release_courier_assigned_orders`), admin только
оркестрирует (блокировка и снятие — ОДНИМ коммитом).

## Модуль reports (M6)

Только роль `admin`. Период `date_from`/`date_to` (date_to включается);
длиннее `REPORTS_MAX_PERIOD_DAYS` — 422. `is_test=False` везде (НЭ8).

| Эндпойнт | Что делает |
|---|---|
| `GET /v1/reports/orders?date_from&date_to` | агрегаты: `by_status`, `in_progress`, `delivered`, `cancelled`, `avg_delivery_minutes` (только по доставленным с записью журнала; `null`, если таких нет) |
| `GET /v1/reports/orders/csv?date_from&date_to` | построчная выгрузка: UTF-8 BOM, разделитель `;`, русские заголовки/статусы (открывается в русском Excel без импорта); имя файла — в `Content-Disposition` |

Время доставки — из журнала (`status_history`: момент «Доставлен» минус
`created_at`), не из `updated_at` (его трогают PATCH/события). Среднее — общая
функция `OrderRepository.delivered_durations` (её же считает дашборд admin).

## Модуль partners (M4: задачи 14–15)

Аутентификация — по заголовку `X-API-Key` (партнёр — внешняя ИС, не
пользователь: JWT тут не используется). Ключ формата `pk_test_<32hex>` /
`pk_live_<32hex>`; в БД лежит **sha256-хэш** ключа (миграция `0003`),
сам ключ показывается партнёру ровно один раз — при регистрации или
перевыпуске. Секрет вебхука (HMAC-SHA256, `X-Signature`, шлёт notify)
выдаётся вместе с ключом и тоже показывается один раз.

| Эндпойнт | Что делает |
|---|---|
| `POST /v1/partners/register` | заявка `pending` + тестовый ключ + секрет вебхука (показ один раз); `webhook_url` — только https; дубль имени — 409 `name_exists` |
| `POST /v1/partners/key/reissue` | перевыпуск атомарно (FOR UPDATE): старый ключ/секрет умирают, новый выдаётся по статусу (pending → `pk_test_`, active → `pk_live_`) |
| `POST /v1/partners/orders` | создание заказа: идемпотентно по `(partner_id, external_id)` — повтор возвращает тот же заказ (200, не 201); дубль гонки добивается уникальным индексом `uq_orders_partner_external` |
| `POST /v1/partners/orders/batch` | пакет до 50 (>50 — 422 целиком): построчный результат, частичный успех допустим, дубль `external_id` внутри батча — строка `failed` с `duplicate_in_batch` |
| `GET /v1/partners/orders` | свои заказы (только свои): `active=true\|history=true`, пагинация |
| `GET /v1/partners/orders/{id}` / `GET /v1/partners/orders/external/{external_id}` | статус заказа (по id и по external_id — ручка поллинга внешней ИС); чужой — 404 |
| `POST /v1/partners/orders/{id}/cancel` | отмена своего заказа до «Забран» с обязательной причиной; после — 409 `invalid_transition`; переход — статус-машина `transition(old, cancelled, Initiator.PARTNER)`; журнал + `order.status_changed` (со снимком `courier_user_id` назначенного курьера — notify шлёт ему уведомление) + пересчёт free/busy курьера — одной транзакцией |
| `PUT /v1/partners/webhook` | обновить URL вебхука (только https); ответ — `PartnerWebhookUpdateResponse` (partner_id, name, status, webhook_url) |
| `PUT /v1/partners/warehouse` | адрес склада по умолчанию (`Address` → JSONB `default_warehouse`); сейчас хранится справочно и не подставляется в `pickup` автоматически |

Ошибки контракта: 401 `{"detail": "..."}` с `WWW-Authenticate: ApiKey`
(`X-API-Key header is required` / неверный формат `pk_test_`/`pk_live_` /
`Invalid API key`); 403 `{"detail": {"code": "partner_blocked"|"partner_rejected",
"reason": "..."}}` (заблокированный/отклонённый партнёр) и `partner_pending`
(`{"code", "message"}` — pending-партнёр пытается создать РАБОЧИЙ заказ до
approve админом); 404/409 `{"detail": {"code", "message"}}`; 422 — валидация
FastAPI списком либо `address_not_geocoded`; 503 — геокодер недоступен;
429 `{"detail": {"code": "rate_limit_exceeded", "reason": "..."}}` — лимит
`PARTNER_RATE_LIMIT` (по умолчанию 100) запросов в минуту на ВСЕ
аутентифицированные ручки партнёра (заказы, статусы, настройки,
перевыпуск), фиксированное окно в Redis (`PARTNER_REDIS_URL`, по
умолчанию — тот же Redis, что у REVOCATION_REDIS_URL). Недоступный по
ходу работы Redis деградирует в in-memory счётчик (лимит продолжает
действовать, 500-х на партнёрских ручках нет). Открытая регистрация —
throttling `PARTNER_REGISTER_RATE_LIMIT` (10/мин на процесс), спам-заявки
также отсеивает модерация.

**Тестовый ключ (НЭ8)**: `pk_test_*` (или явный `is_test=true`) создаёт
заказ с `is_test=true` — он не назначается курьерам (dispatch фильтрует
`/internal/orders/pending`) и не попадает в отчёты. Pending-партнёр
создаёт ТОЛЬКО тестовые заказы. «Approve партнёра = ключ Тестовый →
Рабочий»: после `POST /v1/admin/partners/{id}/approve` перевыпуск выдаёт
`pk_live_`-ключ.

Адреса: если `lat`/`lon` не переданы — координаты подбирает геокодер
dispatch (как у клиентских заказов); не геокодирован — 422
`address_not_geocoded` (в батче — строка `failed` с тем же кодом).
Создание пишет `order.created` (Initiator.PARTNER) той же транзакцией,
что строку заказа и журнал.

## Модуль orders (M3 + назначение/статусы)

**Публичные эндпойнты** (требуют Bearer JWT, см. core.json):

| Эндпойнт | Кто | Что делает |
|---|---|---|
| `POST /v1/orders` | client | создание: заказ + журнал + `order.created` одной транзакцией |
| `POST /v1/orders/quote` | client | расчёт цены/ETA без создания (предпросмотр в мобильной форме) |
| `GET /v1/orders` | client / admin | список: `scope=active\|history`, `status=`, пагинация; клиент видит только свои |
| `GET /v1/orders/{id}` | участники | карточка с ценой (вычисляется на лету) |
| `PATCH /v1/orders/{id}` | client-владелец / admin | изменение до «Забран»; после — `409 order_not_editable` |
| `POST /v1/orders/{id}/cancel` | client / admin | отмена с обязательной причиной; после «Забран» клиентом — `409` |
| `POST /v1/couriers/shift/start` | courier | открыть смену: `shift_status` → `free` (или `busy`, если лимит активных заказов уже полон; в т.ч. из `ending` — передумал заканчивать), событие `courier.shift_changed`; в ответе счётчик active_orders/max_active_orders |
| `POST /v1/couriers/shift/end` | courier | закрыть смену: без активных заказов → `off` сразу; с активными → `ending` «заканчивает смену» (200, репорт Макара): заказы остаются за курьером, новых не назначается, а когда последний закрыт (доставлен/отменён/отказ/снятие) — ядро само переведёт в `off` |
| `GET /v1/couriers/shift` | courier | текущая смена (free/busy/ending/off) + счётчик активных заказов (экран переключателя смены) |
| `GET /v1/couriers/orders` | courier | активные назначенные заказы (assigned/picked_up/in_transit) |
| `GET /v1/couriers/orders/{id}` | courier | карточка назначенного заказа (только свои) |
| `POST /v1/couriers/orders/{id}/status` | courier | «Забран»→«В пути»→«Доставлен», пропуск — `409` |
| `POST /v1/couriers/orders/{id}/refuse` | courier | отказ до «Забран»: заказ → `created`, `order.released` |

**Внутренние эндпойнты** (`/internal/*`, docker-сеть, в OpenAPI/core.json их нет):

| Эндпойнт | Кто вызывает |
|---|---|
| `GET /internal/couriers/available` — кандидаты автоназначения: `[{courier_id, shift_status, active_orders, max_active_orders, degraded}]`, только `free`/`busy` (ending и off новых заказов не получают — репорт Макара), «Активна» и со свободным лимитом; `degraded=true` — нет свежей точки в tracking (курьер остаётся в списке, dispatch фильтрует сам) | dispatch (очередь назначений, sweeper) |
| `POST /internal/orders/{id}/assign` — валидирует курьера и заказ: 200 / 409 `{code,current_status,reason}` (`order_not_assignable`, `courier_off_shift` — off И ending, `courier_limit_reached`) / 404 (заказа или курьера нет) | dispatch (M7) |
| `GET /internal/orders/pending?limit=50` — снимки `created`, не тестовые, старые первыми | dispatch (ФТ-25) |
| `GET /internal/orders/{id}/participant?user_id&role` | tracking (M10, WebSocket) |
| `GET /internal/couriers/{courier_id}/orders/active` | dispatch (M8, маршрут) |
| `GET /internal/users/{user_id}/contacts` — `{email, device_token}` (notify: push/email по users.id) | notify (M12) |
| `GET /internal/partners/{partner_id}/webhook` — `{"url": str\|null, "secret": str}`, 404 — только «партнёра нет»; `url=null` — вебхук не настроен (notify пропускает доставку); легаси-строки без секрета закрыты бэкфиллом миграции 0004 | notify (M13, webhooks) |

**События** (outbox → `delivery.events`, конверт `EventEnvelope` из common):

| Событие | Когда публикуется |
|---|---|
| `order.created` | создание заказа |
| `order.assigned` | `/internal/orders/{id}/assign` (успех) |
| `order.released` | отказ курьера / снятие |
| `order.status_changed` | отмена, статусы курьером |
| `courier.shift_changed` | `POST /v1/couriers/shift/start\|end` и пересчёт по лимиту (в т.ч. авто-`off` у `ending` после последнего заказа); при реальном изменении статуса |

В каждом снимке заказа (OrderSnapshot) есть пара идентификаторов курьера:
`courier_id` — couriers.id (как в БД), `courier_user_id` — users.id того же
курьера (для notify: курьерские push/e-mail создаются по нему). В `order.released`
дополнительно `previous_courier_id` + `previous_courier_user_id` снимаемого.
None — курьер не назначен/профиля нет: уведомления просто не создаются.

Сборка payload заказа — только `app/modules/orders/snapshot.py::build_order_snapshot`
(одна функция на все события и internal-ответы).

**Стоимость** (`app/modules/orders/pricing.py`): `база + за каждый начавшийся км ×
коэф. размера (S/M/L)`, расстояние — по прямой (гаверсинус, `common.geo`).
Цена НЕ хранится в БД и вычисляется на лету — в карточке, списке, ответе
создания и quote. Тарифы из env:

```
ORDER_PRICE_BASE_RUB=199     # база, ₽
ORDER_PRICE_PER_KM_RUB=15    # за начавшийся км, ₽
ORDER_SIZE_COEF_S=1.0        # коэффициенты размера
ORDER_SIZE_COEF_M=1.3
ORDER_SIZE_COEF_L=1.6
```

**Смены и автоназначение**: курьер выходит на смену через `POST /v1/couriers/shift/start`
(статус в БД меняется реально, событие `courier.shift_changed` уходит той же
транзакцией). После этого он виден в `GET /internal/couriers/available`, пока
`shift_status` в `free`/`busy` и активных заказов (assigned/picked_up/in_transit)
меньше `max_active_orders`. При `assign` ядро перепроверяет смену и лимит ПОД
блокировкой (FOR UPDATE заказа и профиля) — гонка «курьер ушёл со смены между
/available и /assign» даёт 409, а не назначение сверх лимита. Отказ по любой
причине не оставляет записей: проверки идут до мутаций заказа/журнала/outbox.

**ending — «заканчивает смену» (репорт Макара)**: `shift/end` с активными
заказами больше не отвечает 409, а ставит `ending`: заказы остаются за
курьером, `/internal/couriers/available` его больше не отдаёт (кандидаты —
только `free`/`busy`), и когда последний активный заказ закрыт (доставлен /
отменён / отказ / снятие), пересчёт по лимиту сам переводит курьера в `off`
— событием `courier.shift_changed`, как и любой переход. `shift/start` из
`ending` возвращает в строй (`free`, либо `busy` при полном лимите) (передумал).
Миграция `0005_shift_status_ending`
добавляет значение в enum Postgres.

**Пересчёт free/busy по лимиту (задача 9 плана)**: «Свободен/Занят» —
вычислимый статус, а не ручной флаг. Каждая мутация заказа, меняющая число
активных заказов курьера (assign / отказ / статусы / отмена), той же
транзакцией пересчитывает смену по чистому правилу
`app/modules/couriers/shift_rules.py::resolve_shift_status`: активных ≥
лимита → `busy` (событие `courier.shift_changed`), слот освободился → `free`,
у `ending` счетчик обнулился → `off`. `off` пересчёт не трогает — «Не на
смене» ставится только руками через `shift/end`. Подписчик dispatch на
`shift_changed` обходит очередь и когда курьер освободился, а не только
когда вышел на смену. Дефолт лимита — 10 (миграция `0002_courier_limit_10`;
существующие строки не трогаются).

**Смена и координаты в available (задача 10)**: `/internal/couriers/available`
возвращает кандидатов на смене, с пользователем «Активна» (заблокированный
админом курьер не кандидат) и со свободным лимитом. Поле `degraded: true` —
у курьера нет свежей точки в tracking (`GET /internal/positions/{id}` → 404
или tracking недоступен); курьер остаётся в списке, dispatch фильтрует сам
(SelectCourier требует позицию). Недоступность tracking — не 500: очередь
назначений продолжает работать на лимите/смене.

**Блокировки (FOR UPDATE)**: `assign`, `release`, `set_status_by_courier` — и
теперь также `cancel` и `PATCH`: отмена и правка читают строку под блокировкой,
поэтому параллельное назначение не «теряется» (отмена видит уже `assigned` и
пишет в историю `assigned → cancelled`, а не `created → cancelled` с пропуском
назначенного курьера).

**OutboxRelay**: при старте приложения (lifespan в `app/main.py`) фоновая задача
публикует неотправленные события из `core.outbox_events` в exchange
`delivery.events`, после публикации помечает строку `published_at`. Нужен
`RABBITMQ_URL` (например, `amqp://courier:mq123@rabbitmq:5672`); без него сервис
работает, события копятся в outbox и уйдут при следующем старте с брокером.
Рестарт не теряет и не дублирует: неотправленное остаётся в таблице, дубль у
потребителя отсекается дедупом по `event_id`. Если брокер/канал умирает в
процессе — ошибка ВЫХОДИТ из `run_forever` (common/outbox.py), внешний
reconnect-цикл в `app/main.py` логирует, ждёт 5 с и пересоздаёт подключение:
релей не зависает навечно на мёртвом канале.

## Запуск и тесты

```bash
# из backend/core (рядом лежит backend/common)
pytest                    # тесты identity + couriers + orders + admin + reports + partners + security + config
alembic upgrade head      # миграции 0001 (схема core) + 0002 (лимит 10) + 0003 (ключи партнёров)
                          # + 0004 (бэкфилл webhook_secret) + 0005 (shift_status 'ending')
```

OpenAPI-спецификация живёт в `docs/openapi/core.json` В КОРНЕ репозитория
(рядом с `backend/` и `mobile/`). Её выгружает скрипт `scripts/export_openapi.py`
из корня репозитория:

```bash
# из корня репозитория
PYTHONPATH=backend uv run python scripts/export_openapi.py

# или из backend/core
PYTHONPATH=.. uv run python ../../scripts/export_openapi.py
```

`/internal/*` в спецификацию не входит (`include_in_schema=False`) и наружу через
Nginx недоступен (404). Из `docs/openapi/core.json` типы для мобильного клиента
генерируются командой `npm run gen:api` в `mobile/`. Подробное руководство для
внешних партнёров по API и вебхукам — в
[docs/partner-integration.md](../../docs/partner-integration.md).

Env-переменные (полный шаблон с комментариями — корневой
[`.env.example`](../../.env.example)): обязательный `JWT_SECRET` (≥32 симв.,
fail-fast на старте); `JWT_ALGORITHM` (HS256), `LOG_LEVEL` (INFO);
`ACCESS_TTL_MINUTES`/`REFRESH_TTL_MINUTES` (15 / 43200 — TTL access/refresh);
`PASSWORD_MIN_LENGTH` (8, не ниже OWASP-минимума); `DATABASE_URL`;
`RABBITMQ_URL` (опционально — релей событий); тарифы выше;
`PROBLEM_CREATED_MINUTES` (по умолчанию 15 — порог «Создан без курьера»);
`REPORTS_MAX_PERIOD_DAYS` (по умолчанию 366 — потолок периода отчётов);
`PARTNER_RATE_LIMIT`/`PARTNER_RATE_WINDOW_SECONDS` (100/60 — лимит запросов
партнёра), `PARTNER_REDIS_URL` (Redis счётчиков; по умолчанию —
`REVOCATION_REDIS_URL`) и `PARTNER_REGISTER_RATE_LIMIT` (10 — throttling
открытой регистрации).
Миграция `0002_courier_limit_10` меняет только server_default
`couriers.max_active_orders` (3 → 10), существующие строки не трогает.
Миграция `0003_partner_api_keys` добавляет `partners.webhook_secret` и
фиксирует семантику `api_key` = sha256-хэш (легаси-ключи открытым текстом
аутентификацию не проходят — перевыпуск).
