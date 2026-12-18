# CHANGES — сервис orders (полный жизненный цикл заказа)

Изменения поверх снимка core, переданного в этой ветке (версия 0.3.0 → 0.4.0).
Новых миграций БД нет: новых колонок не появилось (цена не хранится, размер
посылки лежит в JSONB `orders.parcel`). Контракты `common/event_models.py`
не менялись — новые события не придумывались.

## Новые файлы

| Файл | Назначение |
|---|---|
| `app/modules/orders/pricing.py` | чистый расчёт стоимости: база + за начавшийся км × коэф. S/M/L |
| `app/modules/orders/snapshot.py` | `build_order_snapshot` — ЕДИНСТВЕННОЕ место сборки OrderSnapshot |
| `app/modules/orders/internal_api.py` | /internal-ручки (assign, pending, participant, активные заказы) — скрыты из OpenAPI |
| `tests/orders/conftest.py` | общие хелперы тестов orders |
| `tests/orders/test_orders_create.py` | создание: транзакционность, ровно одно событие, права, 422 |
| `tests/orders/test_orders_list.py` | списки: активные/история, фильтр, пагинация, «клиент видит только свои» |
| `tests/orders/test_orders_edit.py` | PATCH до «Забран», после — 409, пересчёт цены |
| `tests/orders/test_orders_cancel.py` | отмена: причина обязательна, роли, история + событие |
| `tests/orders/test_quote.py` | расчётный эндпойнт для мобильной формы |
| `tests/orders/test_pricing_snapshot.py` | юнит-тесты тарифов и сборки снимка |
| `tests/orders/test_internal_api.py` | assign 200/409/404, pending (НЭ8/ФТ-25), participant (users.id↔couriers.id) |
| `tests/orders/test_outbox_relay.py` | релей: публикация, пометка, рестарт без дублей, отказ брокера |
| `tests/orders/test_courier_flow.py` | статусы курьером, отказ → order.released → переназначение |

## Изменённые файлы

| Файл | Что изменилось |
|---|---|
| `app/config.py` | + `RABBITMQ_URL` (опц.), тарифы `ORDER_PRICE_BASE_RUB`, `ORDER_PRICE_PER_KM_RUB`, `ORDER_SIZE_COEF_{S,M,L}` + валидация |
| `app/modules/orders/schemas.py` | `Parcel.size` (S/M/L, дефолт M) и вес 0,1–30 кг (зеркало мобильной формы, АК-8); `UpdateOrderRequest` (PATCH), `QuoteRequest/Response`, `price_rub` в карточке/списке; контракты /internal: `AssignOrderRequest/Response`, `ConflictResponse`, `ParticipantResponse` |
| `app/modules/orders/repository.py` | чтение FOR UPDATE (assign/release/статусы), списки клиента/все с фильтрами и пагинацией, `list_pending` (НЭ8/ФТ-25), `add`/`add_history` |
| `app/modules/orders/service.py` | вся логика: create (заказ+журнал+outbox одной транзакцией), list, PATCH, cancel, assign, release, статусы курьером, participant, pending, active; `StatusConflictError` → 409 `{code,current_status,reason}` |
| `app/modules/orders/api.py` | все /v1/orders/* реальны (POST/GET/PATCH/cancel/quote); /track остался заглушкой (tracking) |
| `app/modules/couriers/api.py` | `/orders/{id}/refuse` и `/orders/{id}/status` теперь вызывают OrderService (модуль orders — единственный, кто меняет заказ) |
| `app/main.py` | lifespan с OutboxRelay (RABBITMQ_URL), include внутреннего роутера, `setup_logging` из common, версия 0.4.0 |
| `tests/conftest.py` | SQLite-адаптации для outbox: UUID→TEXT-декоратор и BigInteger PK→INTEGER (без них write_event падает на SQLite) |
| `core.json` | регенерирован: 27 путей, /internal отсутствует, quote/PATCH появились |
| `README.md` | таблицы эндпойнтов/событий, тарифы, релей, запуск |

## Решения, которые стоит проверить на ревью

1. **Отказ курьера записывается инициатором `system`** — так требует
   существующая статус-машина (ASSIGNED→CREATED «только system/admin», её тесты
   уже были зелёными). Кто отказался — видно в `previous_courier_id` события
   `order.released`, комментарий курьера — в `reason`. Если хочешь инициатора
   «Курьер» — это правка правила 2 в `status_machine.py` + его тестов.
2. **Цена вычисляется на лету** и не хранится: правка тарифов пересчитывает её
   задним числом (выбор из уточняющих вопросов). Хранить — отдельная колонка
   + миграция 0002.
3. **PATCH не публикует события** — контракта `order.updated` нет; контракты
   меняются только через PR в `common` с уведомлением всех.
4. **`assign` initiator** принимает только `system|admin` (422 на остальных):
   `system` — автоназначение dispatch, `admin` — будущее ручное переназначение.
5. **`/v1/orders` список** для админа показывает все заказы; курьеру закрыт
   (у него свой `/v1/couriers/orders`).

## Env-переменные добавить в свой .env (новых обязательных нет)

```
RABBITMQ_URL=amqp://courier:mq123@rabbitmq:5672   # опционально: включает OutboxRelay
ORDER_PRICE_BASE_RUB=199
ORDER_PRICE_PER_KM_RUB=15
ORDER_SIZE_COEF_S=1.0
ORDER_SIZE_COEF_M=1.3
ORDER_SIZE_COEF_L=1.6
```

Зависимостей новых нет (aio-pika уже в pyproject); Dockerfile менять не нужно.

---

# CHANGES — интеграция с notify (v0.4.0 → v0.5.0)

Требования notify (M12): курьерские push/e-mail создаются по `users.id`, а не по
`couriers.id`. Реализованы полностью; **контракт событий менялся — PR обязан
нести метку `contract-change`**.

## Контракт common/event_models.py (изменение!)

| Модель | Что добавлено |
|---|---|
| `OrderSnapshot` | `courier_user_id: int \| None` — users.id курьера; заполняется во всех событиях (created/assigned/status_changed/released) и /internal-ответах. None — курьер не назначен/профиля нет: курьерские уведомления не создаются, ошибок нет |
| `OrderReleased` | `previous_courier_user_id: int \| None` — users.id снимаемого курьера (previous_courier_id остаётся couriers.id) |

Оба поля опциональные (`None` по умолчанию) — старые события в RabbitMQ/очередях
остаются валидными, потребители не ломаются при развёртывании.

## Изменённые файлы core

| Файл | Что изменилось |
|---|---|
| `app/modules/couriers/repository.py` | + `get_profile_by_id(couriers.id)` — обратный маппинг для courier_user_id |
| `app/modules/orders/service.py` | + `_courier_user_id()`: couriers.id → users.id через профиль; заполняется в assign (снимок order.assigned), release (previous_courier_user_id), статусах курьера (снимок status_changed), активных заказах курьера |
| `app/modules/orders/snapshot.py` | `build_order_snapshot(order, courier_user_id=None)` — параметр с защитой: courier_user_id не проставляется, если в заказе нет courier_id |
| `app/modules/identity/schemas.py` | + `UserContactsResponse` (email, device_token) |
| `app/modules/identity/internal_api.py` | НОВЫЙ: `GET /internal/users/{user_id}/contacts` — 200 `{email, device_token:null}`, 404 если пользователя нет; без JWT (закрытая docker-сеть), скрыт из OpenAPI |
| `app/main.py` | include identity-internal роутера; версия 0.5.0 |
| `tests/identity/test_identity_internal.py` | НОВЫЙ: contacts 200/404/без JWT, courier_user_id — тоже users.id |
| `tests/orders/*` | ассерты courier_user_id/previous_courier_user_id в событиях (assign, released, status_changed, created, active) |

`order.eta_changed` core НЕ публикует (его публикует dispatch, там client_id уже
users.id) — пункт требований не требует изменений в core.

## Решения, которые стоит проверить на ревью

6. **Обратный маппинг — SELECT на каждое событие с курьером** (профиль по
   `couriers.id` из `session.get`). Проще и честнее, чем денормализация
   `orders.courier_user_id` колонкой (та потребовала бы миграцию и могла
   разъезжаться при переносе заказа). Нагрузка: +1 SELECT на мутацию заказа.
7. **`device_token` всегда `null`** — колонки/хранилища токенов пока нет. Контракт
   разрешает null («push-строки skipped, лента работает»). Появится хранилище —
   значение потечёт без изменения контракта ручки.
8. **Ручка contacts живёт в identity** (владелец таблицы users), не в orders.
   Mount: отдельный internal-роутер, тот же паттерн include_in_schema=False.
9. **`courier.shift_changed` НЕ несёт courier_user_id** — в требованиях его нет;
   если notify нужен user_id и для смен (например «смена окончена»), это ещё одно
   изменение контракта — пусть явно запросит.
10. **Поля опциональные в контракте** (не required) — иначе старые события в
    очередях при развёртывании стали бы невалидными. Consumers'ам рекомендуется
    обрабатывать None без ошибок (notify уже так умеет).
