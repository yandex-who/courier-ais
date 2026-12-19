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

Модули admin (M5) и reports (M6) реальны (заглушек нет); из заглушек остался
только partners (M4) — ключи, идемпотентность и батч будут позже.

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
| `POST /v1/couriers/shift/start` | courier | открыть смену: `shift_status` → `free`, событие `courier.shift_changed`; в ответе счётчик active_orders/max_active_orders |
| `POST /v1/couriers/shift/end` | courier | закрыть смену: `shift_status` → `off`, событие `courier.shift_changed`; с активными заказами — 409 `active_orders_exist` (сначала довезти/отказаться, потом закрыть смену) |
| `GET /v1/couriers/shift` | courier | текущая смена + счётчик активных заказов (экран переключателя смены) |
| `GET /v1/couriers/orders` | courier | активные назначенные заказы (assigned/picked_up/in_transit) |
| `GET /v1/couriers/orders/{id}` | courier | карточка назначенного заказа (только свои) |
| `POST /v1/couriers/orders/{id}/status` | courier | «Забран»→«В пути»→«Доставлен», пропуск — `409` |
| `POST /v1/couriers/orders/{id}/refuse` | courier | отказ до «Забран»: заказ → `created`, `order.released` |

**Внутренние эндпойнты** (`/internal/*`, docker-сеть, в OpenAPI/core.json их нет):

| Эндпойнт | Кто вызывает |
|---|---|
| `GET /internal/couriers/available` — кандидаты автоназначения: `[{courier_id, shift_status, active_orders, max_active_orders, degraded}]`, только на смене, «Активна» и со свободным лимитом; `degraded=true` — нет свежей точки в tracking (курьер остаётся в списке, dispatch фильтрует сам) | dispatch (очередь назначений, sweeper) |
| `POST /internal/orders/{id}/assign` — валидирует курьера и заказ: 200 / 409 `{code,current_status,reason}` (`order_not_assignable`, `courier_off_shift`, `courier_limit_reached`) / 404 (заказа или курьера нет) | dispatch (M7) |
| `GET /internal/orders/pending?limit=50` — снимки `created`, не тестовые, старые первыми | dispatch (ФТ-25) |
| `GET /internal/orders/{id}/participant?user_id&role` | tracking (M10, WebSocket) |
| `GET /internal/couriers/{courier_id}/orders/active` | dispatch (M8, маршрут) |
| `GET /internal/users/{user_id}/contacts` — `{email, device_token}` (notify: push/email по users.id) | notify (M12) |

**События** (outbox → `delivery.events`, конверт `EventEnvelope` из common):

| Событие | Когда публикуется |
|---|---|
| `order.created` | создание заказа |
| `order.assigned` | `/internal/orders/{id}/assign` (успех) |
| `order.released` | отказ курьера / снятие |
| `order.status_changed` | отмена, статусы курьером |
| `courier.shift_changed` | `POST /v1/couriers/shift/start\|end` (при реальном изменении статуса) |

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
`shift_status != off` и активных заказов (assigned/picked_up/in_transit) меньше
`max_active_orders`. При `assign` ядро перепроверяет смену и лимит ПОД
блокировкой (FOR UPDATE заказа и профиля) — гонка «курьер ушёл со смены между
/available и /assign» даёт 409, а не назначение сверх лимита. Отказ по любой
причине не оставляет записей: проверки идут до мутаций заказа/журнала/outbox.

**Пересчёт free/busy по лимиту (задача 9 плана)**: «Свободен/Занят» —
вычислимый статус, а не ручной флаг. Каждая мутация заказа, меняющая число
активных заказов курьера (assign / отказ / статусы / отмена), той же
транзакцией пересчитывает смену по чистому правилу
`app/modules/couriers/shift_rules.py::resolve_shift_status`: активных ≥
лимита → `busy` (событие `courier.shift_changed`), слот освободился → `free`.
`off` пересчёт не трогает — «Не на смене» ставится только руками через
`shift/end`. Подписчик dispatch на `shift_changed` обходит очередь и когда
курьер освободился, а не только когда вышел на смену. Дефолт лимита — 10
(миграция `0002_courier_limit_10`; существующие строки не трогаются).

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
pytest                    # 369 тестов: identity + couriers + orders + admin + reports + security + config
python export_openapi.py  # регенерация docs/openapi/core.json (UTF-8, /internal скрыт)
alembic upgrade head      # миграции 0001 (схема core) + 0002 (лимит курьера 10)
```

OpenAPI-спецификация живёт в `docs/openapi/core.json` В КОРНЕ репозитория
(рядом с `backend/` и `mobile/`) — оттуда типы для мобильного клиента
генерирует `mobile/scripts/export_openapi.py`. `export_openapi.py` сервиса
пишет именно туда (переопределение пути — env `CORE_OPENAPI_OUT`).

Env-переменные: обязательный `JWT_SECRET` (≥32 симв., fail-fast на старте);
`DATABASE_URL`; `RABBITMQ_URL` (опционально — релей событий); тарифы выше;
`PROBLEM_CREATED_MINUTES` (по умолчанию 15 — порог «Создан без курьера»);
`REPORTS_MAX_PERIOD_DAYS` (по умолчанию 366 — потолок периода отчётов).
Миграция `0002_courier_limit_10` меняет только server_default
`couriers.max_active_orders` (3 → 10), существующие строки не трогает.
Миграций для admin/reports НЕ появилось: новые статусы (`rejected`/`blocked`)
кладутся в существующие строковые колонки `users.status`/`partners.status`.
