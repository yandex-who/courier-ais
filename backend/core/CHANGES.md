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

---

# CHANGES — правки по ревью core-order-service (v0.5.0 → v0.6.0)

Шесть замечаний ревью к прошлому архиву; все закрыты. Новых миграций БД и новых
env-переменных нет. Контракт событий НЕ менялся: `courier.shift_changed` уже
был предусмотрен в common/event_models.py и теперь реально публикуется.

## 1. GET /internal/couriers/available (его не было — автоназначение не работало)

| Файл | Что изменилось |
|---|---|
| `app/modules/couriers/internal_api.py` | НОВЫЙ: `GET /internal/couriers/available` — список `[{courier_id, shift_status, active_orders, max_active_orders}]`; внутренняя (без JWT, `include_in_schema=False`, в core.json/Nginx её нет) |
| `app/modules/couriers/service.py` | `available_couriers()`: только `shift_status != off` и `active_orders < max_active_orders`; `active_orders` — заказы в `assigned/picked_up/in_transit` |
| `app/modules/orders/repository.py` | `active_counts_by_courier()` — один GROUP BY-запрос на всех курьеров |
| `app/modules/couriers/schemas.py` | `AvailableCourierResponse` |
| `app/main.py` | include couriers-internal роутера |
| `tests/couriers/test_available.py` | НОВЫЙ: фильтры off/лимит, счёт только активных статусов, пустой список, без JWT, скрыт из OpenAPI, живой цикл «закрыл смену — выпал из available» |

Контракт совпадает с потреблением dispatch (`assignment/gateways.py::available_couriers`):
`courier_id` — core.couriers.id; пустой список — штатный 200 (dispatch → NO_COURIER,
не NO_DATA: заказ остаётся в очереди на следующий обход).

## 2. Смены больше не заглушки (e2e заказ → dispatch → назначение оживает)

`POST /v1/couriers/shift/start|end` реально меняют `couriers.shift_status` в БД
и публикуют `courier.shift_changed` ОДНОЙ транзакцией (контракт события уже
существовал — изменений common не потребовалось). Смена пишется под
`SELECT ... FOR UPDATE` профиля; повторный вызов без смены статуса — 200 без
события (идемпотентность). «busy» тоже на смене — попадает в available при
свободном лимите. Сидирование не нужно: курьер выходит на смену сам, e2e
проверяем флоу shift/start → available → assign.

| Файл | Что изменилось |
|---|---|
| `app/modules/couriers/service.py` | `start_shift`/`end_shift`/`_set_shift` + `write_event(CourierShiftChanged)` |
| `app/modules/couriers/api.py` | эндпойнты реальные (async), 403 без профиля, «(заглушка)» снята |
| `app/modules/couriers/repository.py` | `list_on_shift()`, `get_profile_by_id_for_update()` |
| `tests/couriers/test_shift.py` | НОВЫЙ: статус в БД, событие с контрактными полями, идемпотентность, 403/401 |

## 3. POST /internal/orders/{id}/assign валидирует курьера и заказ

| Проверка | Ответ | Почему |
|---|---|---|
| курьера нет в core.couriers | 404 `Courier not found` | было бы FK violation → 500 → GatewayUnavailable → бесконечные ретраи; 404 dispatch трактует как NOT_FOUND и не роняет обработку |
| курьер `off` | 409 `courier_off_shift` | защита от гонки «ушёл со смены между /available и /assign» |
| лимит активных заказов полон | 409 `courier_limit_reached` | защита от гонки «набрал лимит между /available и /assign» |
| `initiator=system` + `is_test`/`auto_assign_disabled` | 409 `order_not_assignable` | НЭ8/ФТ-44 (вторая линия после фильтра pending); admin (ручное переназначение) назначает и их |

Профиль курьера читается `get_profile_by_id_for_update` — проверка смены/лимита
идёт под блокировкой и не гоняется с параллельным assign того же курьера.
Все проверки — ДО мутаций: отказ не оставляет ни изменения заказа, ни
status_history, ни outbox_events (тест `test_missing_courier_404_not_500` и
`_no_side_effects` в `tests/orders/test_internal_api.py`, класс
`TestAssignValidations`).

| Файл | Что изменилось |
|---|---|
| `app/modules/orders/service.py` | валидации в `assign_order`, `CourierNotFoundError`; профиль уже загружен — courier_user_id берётся из него без второго SELECT |
| `app/modules/orders/internal_api.py` | 404 `Courier not found` |
| `tests/orders/test_internal_api.py` | +8 тестов: 404 курьера, off-смена, лимит, is_test/auto_assign_disabled для system/admin, атомарность отказа |

## 4. FOR UPDATE в cancel и PATCH (гонки при отмене/редактировании)

`cancel_order` и `update_order` теперь читают строку `get_by_id_for_update`
(как assign/release/статусы): сценарий «dispatch назначает одновременно с
отменой» сериализуется на строке заказа — отмена видит уже `assigned` и пишет
в историю `assigned → cancelled`, а не `created → cancelled` с пропуском
назначенного курьера; правка адресов не пересекается с назначением.

| Файл | Что изменилось |
|---|---|
| `app/modules/orders/service.py` | `get_by_id_for_update` в `cancel_order`/`update_order` + докстринги |
| `tests/orders/test_orders_cancel.py` | +2: шпион блокировки; живой сценарий created→assigned→cancelled |
| `tests/orders/test_orders_edit.py` | +1: шпион блокировки PATCH |

## 5. OutboxRelay переподключается при обрыве брокера (common/outbox.py)

`run_forever` больше не глотает исключения: ошибка брокера/канала выходит
наружу и попадает в reconnect-цикл `_run_outbox_relay` (core/app/main.py),
который логирует, ждёт 5 с и пересоздаёт подключение с publisher. Раньше
релей вечно логировал «outbox relay error» и никогда не переподключался.
Неопубликованные строки не теряются (published_at остаётся NULL), дубли
отсекаются потребителями по event_id. Код общий для всех сервисов, но
`run_forever` кроме core сейчас никто не использует — чужих сборок не ломаем.

| Файл | Что изменилось |
|---|---|
| `common/outbox.py` | `run_forever` без try/except — исключения пробрасываются |
| `core/app/main.py` | комментарий reconnect-цикла актуализирован |
| `common/tests/test_outbox.py` | +2 юнит-теста (ошибка выходит; пустой проход — цикл живёт); СИНХРОННЫЕ через `asyncio.run` — см. последний раздел |
| `core/tests/orders/test_outbox_relay.py` | +2 теста на живой БД (ConnectionError наружу; строки не помечены) |

## 6. docs/openapi/core.json (мобильный клиент не находил спецификацию)

`backend/core/core.json` ПЕРЕНЕСЁН в `docs/openapi/core.json` В КОРНЕ
репозитория (рядом с backend/ и mobile/) — оттуда типы генерирует
`mobile/scripts/export_openapi.py`. `export_openapi.py` сервиса теперь пишет
именно туда (env `CORE_OPENAPI_OUT` — переопределение для CI/контейнера),
файл перегенерирован: 27 путей, `/internal/*` в схеме по-прежнему нет,
версия 0.6.0, смены в описании уже без пометки «заглушка».

## Итоги

- Тесты: core **259 passed** (было 233), common **71 passed** (было 69); всего +28.
- Миграций нет, env-переменных новых нет, контракт событий не менялся —
  метка `contract-change` для ЭТОГО PR не нужна (она была на предыдущем:
  courier_user_id / previous_courier_user_id).
- Распаковка архива: `core/` и `common/` — в `backend/`; `docs/openapi/` —
  в корень репозитория (где лежат backend/ и mobile/).

## Решения, которые стоит проверить на ревью

11. **`courier.shift_changed` без courier_user_id** — так в контракте
    (см. предыдущий раздел, п. 9). notify для смен уведомлений не строит.
12. **Смена закрывается при активных заказах** — shift/end не блокируется,
    если у курьера назначенные заказы: они остаются за ним и должны быть
    довезены (лимит для НОВЫХ назначений закрыт через available/assign).
    Запрет закрывать смену с активными заказами — предметное решение,
    при необходимости добавим 409 отдельным PR.
13. **off-курьер в assign — 409, а не 404** — «курьер есть, но не на смене»:
    это конфликт состояния, тело `{code, current_status, reason}` позволяет
    dispatch понять причину; 404 оставлен для «профиля нет вообще».
14. **Для system is_test/auto_assign_disabled отклоняются и в assign** —
    двойная защита (плюс фильтр pending): гонка «создали is_test после
    /pending» безопасна. admin ограничение не применяется (ручное
    переназначение), как предложено в ревью.

---

# CHANGES — CI `uv lock --check`: корневой uv.lock воркспейса (файловый фикс, версия core не менялась)

Репозиторий — uv-workspace: единый корневой `uv.lock` (в корне репо, рядом с
backend/ и mobile/) поверх участников `backend/{core,dispatch,notify,tracking}`.
CI-шаг `uv lock --check` перепроверяет ЕГО, поэтому устаревание одного корневого
лока роняет все четыре джобы разом (ошибка в «core, dispatch, notify, tracking»
одна и та же), а «Resolved 53 packages» в логе — объединённый резолв всего
воркспейса (в песочнице по моему снапшоту объединение даёт 52 пакета —
плюс-минус одна зависимость, значит чей-то pyproject в репо уже уехал вперёд).

Что именно протухло из-за этого PR: uv.lock фиксирует и версии членов
воркспейса, а core в этом PR прошёл 0.3.0 → 0.6.0. Любая правка pyproject
члена требует перегенерации корневого лока.

Фикс — одна команда на корне репозитория, её результат закоммитить в ЭТОТ PR
(иначе лок остаётся устаревшим и CI красный и после мержа):

```
cd C:\courier-ais
uv lock
git add uv.lock
```

В архив uv.lock не вложен: он резолвится от корневого `pyproject.toml`
(workspace-описание), которого нет в моём снапшоте, а генерировать вслепую от
чужого workspace-описания ненадёжно (расхождение уже в ±1 пакет). Если
прислать корневой pyproject.toml — сгенерирую точный `uv.lock` и положу его в
архив отдельной итерацией.

`backend/core/uv.lock` в архиве нет и быть не должно: при корневом
воркспейс-локе лок-файл в папке члена воркспейса игнорируется и был бы мусором
в диффе PR. Если в вашу копию уже успел попасть такой файл из предыдущей
итерации архива — удалите его вручную: `Remove-Item backend\core\uv.lock`.

Архив разложен от корня репозитория: `backend/core/…`, `backend/common/…`,
`docs/openapi/core.json` — распаковка одной командой в корень репо:

```
tar -xf core-notify-integration.zip -C <корень репозитория>
```

---

# CHANGES — common-тесты под CI без pytest-asyncio (файловый фикс)

CI запускает тесты common в минимальном окружении — pytest БЕЗ async-плагина
(по логу рядом с pytest ставится всего 5 пакетов). Два моих новых теста
`run_forever` были `async def` с меткой `pytest.mark.asyncio` → падали
«async def functions are not natively supported» + PytestUnknownMarkWarning
(2 failed, 69 passed).

Оба теста переписаны синхронными: сценарий гоняется через `asyncio.run()`,
плагин не нужен вообще. Проверки не изменились: ConnectionError выходит
наружу к reconnect-циклу; пустой проход держит цикл живым. Остальные тесты
common асинхронных не имеют — джоба целиком зелёная в любом окружении:
71 passed и без плагина, и с pytest-asyncio.

| Файл | Что изменилось |
|---|---|
| `common/tests/test_outbox.py` | `TestRunForeverPropagation` → синхронные тесты через `asyncio.run()`, метки `pytest.mark.asyncio` убраны |

---

# CHANGES — модуль couriers: смены по лимиту + кандидаты с координатами (v0.6.0 → v0.7.0)

Задачи 9–11 Блока 3 плана работ (Макар). Контракт событий НЕ менялся
(`courier.shift_changed` уже был в `common/event_models.py`); в ответе
`/internal/couriers/available` добавлено ОПЦИОНАЛЬНОЕ поле `degraded` —
dispatch (`gateways.py`) читает свои 4 поля по ключам и не ломается.
Миграция одна: `0002_courier_limit_10` (server_default лимита 3 → 10,
существующие строки не трогает). Новых env-переменных нет.

## 1. free/busy пересчитывается по лимиту активных заказов (задача 9)

«Занят/Свободен» — вычислимый статус: каждая мутация заказа, меняющая число
активных заказов курьера (assign / отказ / статусы / отмена), той же
транзакцией пересчитывает смену и при реальном изменении публикует
`courier.shift_changed`. Дефолт лимита поднят с 3 до 10 (как в задаче:
«статус пересчитывается по лимиту активных заказов (по умолчанию 10)»).

Правило — чистая функция `app/modules/couriers/shift_rules.py::resolve_shift_status`
(без БД и сети): `active_orders >= max_active_orders` → busy, иначе free;
`off` — «запертый» статус, пересчёт его не меняет (назначение админом заказа
off-курьеру смену не открывает). Вызывает её модуль orders (он — единственный,
кто меняет заказ) в `_recalc_courier_shift`: той же транзакцией с заказом,
событие не может «перегнать» назначение или отстать от него. Важно: сессия
с `autoflush=False` — перед подсчётом слота делается flush, иначе счётчик
видел бы состояние ДО мутации (тест `test_refuse_frees_busy_courier` ловит).

Подписчик dispatch (`consumers.on_shift_changed`) получает события и при
освобождении курьера — очередь переназначения обходится без ручного sweeper.

| Файл | Что изменилось |
|---|---|
| `app/modules/couriers/shift_rules.py` | НОВЫЙ: `resolve_shift_status` (free/busy/off правило) + `shift_changed_event` |
| `app/modules/orders/service.py` | `_recalc_courier_shift()` вызывается в `assign_order` (+1 слот), `release_order`, `set_status_by_courier` (delivered), `cancel_order` |
| `app/db/models.py` | `Courier.max_active_orders` default 3 → 10 |
| `alembic/versions/0002_courier_limit_10.py` | НОВЫЙ: server_default 10 (существующие строки не трогаются), downgrade → 3 |
| `tests/couriers/test_shift_rules.py` | НОВЫЙ: юнит-тесты правила (off заперт, busy при >=, ошибки на кривых входах) |
| `tests/couriers/test_shift.py` | +TestShiftRecalcByLimit: assign заполнил лимит → busy + событие + выпал из available; доставка/отказ освободили слот → free; off остаётся off |

## 2. /internal/couriers/available: «Активна» + свежие координаты (задача 10)

Кандидат теперь = на смене + пользователь «Активна» + лимит не исчерпан.
Координаты — у tracking: новый клиент `app/modules/couriers/positions.py`
(`GET /internal/positions/{id}`, 200 = свежая, 404 = нет точки) помечает
курьера `degraded=true`, если точки нет ИЛИ tracking недоступен (сетевая
ошибка/не-200/кривой JSON — никогда не бросает наружу): ручка available
не превращается в 500, очередь назначений живёт на лимите/смене
(«tracking недоступен → degraded-поле, не 500» — дословно из задачи).
Курьер без свежей точки остаётся в списке: dispatch сам его отфильтрует
(SelectCourier требует last_position_at), состав кандидатов не сжимается.

| Файл | Что изменилось |
|---|---|
| `app/modules/couriers/positions.py` | НОВЫЙ: TrackingPositions (httpx, timeout 2 c, один клиент на процесс) + dependency `get_positions` + `close_positions` (lifespan) |
| `app/modules/couriers/service.py` | `available_couriers(positions=...)`: фильтр «Активна» через `list_on_shift_active`, degraded по tracking |
| `app/modules/couriers/repository.py` | +`list_on_shift_active()`: JOIN users, `users.status == 'active'` |
| `app/modules/couriers/schemas.py` | `AvailableCourierResponse.degraded` (опц., default False — старым потребителям без разницы) |
| `app/modules/couriers/internal_api.py` | внедрение `positions` через FastAPI-зависимость (в тестах подменяется) |
| `app/main.py` | `close_positions()` в lifespan shutdown |
| `tests/couriers/conftest.py` | НОВЫЙ: FakePositions (fresh-set/error-режимы, контракт «не бросает») |
| `tests/couriers/test_available.py` | +TestAvailableDegraded (нет точки → degraded; tracking лежит → 200 без 500; по одному запросу на курьера) и TestAvailableBlockedUser (заблокирован — не кандидат) |

## 3. GET /v1/couriers/shift + счётчики (задача 9/экран смены у Паши)

Новый эндпойнт чтения текущей смены (восстановление экрана после старта
приложения), а start/end теперь возвращают `active_orders` и
`max_active_orders` — мобильный экран смены рисует «Свободен/Занят/Не на
смене + счётчик заказов из ответа» (задача 6 блока Паши) одним ответом.

| Файл | Что изменилось |
|---|---|
| `app/modules/couriers/api.py` | +`GET /v1/couriers/shift`; счётчики в start/end |
| `app/modules/couriers/service.py` | +`get_shift()` |
| `app/modules/couriers/schemas.py` | +`ShiftStatusResponse`; `StartShiftResponse/EndShiftResponse` со счётчиками |
| `tests/couriers/test_shift.py` | +TestGetShift (off до старта, free со заказами, 401/403), счётчики в start/end |

## 4. Убраны мёртвые заглушки accept/location

`POST /v1/couriers/orders/{id}/accept` и `POST /v1/couriers/location` были
OpenAPI-заглушками и не несли логики: accept не входит в статус-машину
(первый статус курьера — «Забран», кнопки «принять» в мобильном ТЗ нет),
location — зона ответственности tracking (`POST /v1/tracking/points`,
ingest/public_api). Роуты удалены, `UpdateLocationRequest` — тоже;
`mobile/src/shared/api/index.ts` эти пути не вызывает (schema.ts
перегенерируется из core.json). core.json: 26 путей (было 27), мёртвых
заглушек в `/v1/couriers/*` больше нет.

## Итоги

- Тесты: core **301 passed** (было 280, +21), common 76 passed, dispatch
  71 passed (контракт available не сломан — `degraded` опционален).
- Миграция одна (0002), env-переменных новых нет, контракт событий не
  менялся — метка `contract-change` не нужна.
- core.json перегенерирован: 26 путей, /internal скрыт, версия 0.7.0.
- Корневой `uv.lock` НЕ вложен (как и в прошлый PR): после поднятия версии
  core в pyproject запустите в корне репо `uv lock` и закоммитете его в
  этот PR, иначе CI-шаг `uv lock --check` красный.

## Решения, которые стоит проверить на ревью

15. **busy при `active_orders >= max_active_orders`** (не `>`): заполненный
    лимит не оставляет слота под следующее назначение; `available` и так
    исключает курьера при `active_orders < max`, здесь то же правило с
    другой стороны.
16. **off «заперт» для пересчёта** — назначение админом заказа off-курьеру
    смену не открывает; «занятеть» уходящего со смены было бы сюрпризом для
    мобильного экрана (он показывает «Не на смене» с активными заказами).
17. **degraded не удаляет курьера из available** — состав кандидатов
    считается из БД (одна транзакция), tracking — внешний сервис; удалять
    из-за него — смешать источники данных в одном ответе. SelectCourier
    всё равно требует свежую позицию, так что поведение dispatch идентично.
18. **flush перед подсчётом слота** — сессия `autoflush=False`: без flush
    release/статусы считали бы СТАРЫЙ набор активных заказов (заказ ещё в
    сессии с назначенным курьером). flush не коммитит — атомарность
    транзакции сохранена.
19. **Миграция меняет только server_default** — админские правки лимита
    (M5) и сид-данные переживают развёртывание; поднять/опустить лимит
    всем — отдельное решение, не миграция.

---

# CHANGES — модули admin и reports: модерация, блокировки, дашборд, отчёты (v0.7.0 → v0.8.0)

Реализованы M5 (задачи 12–13 плана: заявки курьеров и партнёров, блокировка,
ручное переназначение, проблемные заказы, дашборд, поиск, история) и M6
(задача 16: агрегаты за период + CSV с UTF-8 BOM, `is_test=False` — НЭ8).
Новых миграций БД нет: новые статусы (`rejected`/`blocked` у users,
`active`/`rejected`/`blocked` у partners) кладутся в существующие строковые
колонки `status` (String(20)); контракты `common/event_models.py` не менялись
— используются существующие `order.released` / `order.assigned` с
`initiator=admin`. Модуль partners (M4: ключи, идемпотентность, батч) —
по-прежнему заглушка, модерация меняет только его статус.

## Новые файлы

| Файл | Назначение |
|---|---|
| `app/modules/reports/schemas.py` | `OrdersReportResponse` (агрегаты, avg только по «Доставлен») |
| `tests/admin/__init__.py`, `conftest.py` | хелперы: регистрация через API, ORM-сид профилей/заказов/партнёров, `FakePositions` (tracking без сети) |
| `tests/admin/test_moderation.py` | заявки курьеров/партнёров: списки, approve/reject, 409/404, 401/403 |
| `tests/admin/test_block.py` | блокировка курьера: все `assigned` → `created` + `order.released` (initiator=admin) одной транзакцией; «Забран»/«В пути» остаются; идемпотентность; `cannot_block_admin` |
| `tests/admin/test_reassign.py` | переназначение: created/assigned → новый курьер, `auto_assign_disabled=True` (ФТ-44), заказ исчезает из `/internal/orders/pending`, все 409/404 по контракту |
| `tests/admin/test_dashboard_problematic.py` | дашборд (числа на seed-данных, заблокированный не «свободный», НЭ8) и проблемные: все три причины (`no_courier`, `expected_at_overdue`, `no_courier_geo`) |
| `tests/admin/test_search_history.py` | поиск по номеру/телефону/адресу, is_test в поиске, пагинация; история заказа с инициаторами |
| `tests/reports/test_reports.py` | агрегаты за период (НЭ8: is_test не считается, вне периода нет), avg только по доставленным с журналом; CSV: BOM, `;`, русские заголовки, Content-Disposition; 401/403/422 |

## Изменённые файлы

| Файл | Что изменилось |
|---|---|
| `app/modules/admin/api.py` | заглушки → 15 реальных роутов `/v1/admin/*` (заявки, партнёры, блокировки, reassign, проблемные, поиск, история, дашборд) |
| `app/modules/admin/schemas.py` | реальные схемы: `user_id` как идентификатор заявки (профиля ещё нет), коды причин проблемных, `DashboardResponse` + `avg_delivery_minutes`/`orders_delivered` |
| `app/modules/admin/service.py` | оркестрация: модерация (approve создаёт профиль `off`/лимит 10), блокировка ОДНИМ коммитом со снятием заказов, проблемные (3 критерия), дашборд |
| `app/modules/admin/repository.py` | заявки (NOT EXISTS по профилю), `get_*_for_update`, партнёры, курьеры по сменам (JOIN users — только «Активные») |
| `app/modules/reports/api.py` | 2 роута: агрегаты + CSV; период валидируется (from > to / длиннее `REPORTS_MAX_PERIOD_DAYS` → 422) |
| `app/modules/reports/repository.py` | периодические выборки (GROUP BY по статусам, список для CSV, карта `delivered_at`); всё `is_test=False` |
| `app/modules/reports/service.py` | сборка ответа и CSV: BOM, `;`, русские заголовки/статусы, цена на лету |
| `app/modules/orders/service.py` | + `reassign_order` (снятие+назначение+`auto_assign_disabled` одним коммитом), `release_courier_assigned_orders` (снятие всех `assigned` при блокировке, `commit=False` для атомарности с `users.status`); общий хелпер `_release_locked`; `assign_order`/+`initiator_id` (dispatch не передаёт, admin передаёт); вся мутация заказа осталась в orders (инвариант README) |
| `app/modules/orders/repository.py` | + `as_utc` (SQLite naive ↔ Postgres aware), запросы для admin: снятие под FOR UPDATE, кандидаты проблемных, `delivered_durations` (общее для дашборда и отчётов), `search` (JSONB `->>` + ILIKE: номер/телефоны/адреса), `list_history` |
| `app/dependencies.py` | + `get_current_admin` — единая проверка роли admin для admin и reports (403 не админу, 401 без токена) |
| `app/config.py` | + `PROBLEM_CREATED_MINUTES` (15), `REPORTS_MAX_PERIOD_DAYS` (366) + fail-fast проверки |
| `app/main.py` | версия 0.8.0; описание: admin/reports реальные, из заглушек остался только partners |
| `pyproject.toml` | версия 0.8.0 |
| `README.md` | таблицы эндпойнтов admin/reports, env, инвариант мутаций, счётчик тестов |
| `docs/openapi/core.json` | регенерирован: 40 путей (было 26), admin/reports реальны, /internal скрыт |

## Решения, которые стоит проверить на ревью

20. **Заявка курьера = user role=courier БЕЗ профиля** (`NOT EXISTS` по
    `core.couriers`): identity не создаёт профиль при регистрации и всем
    ставит `status='active'`, поэтому профиль — естественный маркер
    «подтверждён» (курьер без него и так получает 403 на курьерских роутах).
    `reject` ставит `status='rejected'` — из списка заявка исчезает,
    повторный approve невозможен. План (задача 4) хотел бы отдельный
    статус «Ожидает подтверждения» в identity — не трогал готовый модуль
    автора; если решите править identity — approve/reject не изменятся.
21. **Блокировка не отзывает выданные токены**: `users.status='blocked'`
    проверяется только косвенно (`/internal/couriers/available` фильтрует
    кандидатов, UI смотрит `/v1/auth/me`). Вход с действующим access-токеном
    работает до конца TTL (15 минут) — отзыв по статусу это правка identity
    (`login`/`refresh`), автор модуля решил бы её сам.
22. **Снятие при блокировке — только `assigned`**: «Забран»/«В пути»
    остаются за курьером (посылка на руках, статус-машина не выводит их в
    «Создан»). Ручное переназначение для них тоже недоступно (409
    `order_not_reassignable`) — if needed, отдельное решение по домену.
23. **`auto_assign_disabled=true` пишется при ЛЮБОМ ручном назначении**
    админом (в т.ч. когда заказ был без курьера): ФТ-44 трактован как
    «после ручного выбора админа заказ — зона ручного управления» (dispatch
    не перехватывает его, даже если новый курьер откажется). Если нужна
    автоочередь после отказа — снимайте флаг руками (PATCH нет, придётся
    добавить) — не стал придумывать поведение, которого нет в плане.
24. **Проблемные «нет гео > 10 мин»** реализованы через tracking-клиент
    (`has_position`, TTL 60–120 с): «свежей точки нет» ≈ «> 10 минут не
    выходил в эфир». Порог `PROBLEM_CREATED_MINUTES` (15) — env; отдельного
    порога для гео нет — tracking хранит только свежие точки, возраст
    старших ядру неизвестен. Недоступность tracking помечает все заказы
    «в работе» как `no_courier_geo` (не 500) — как `degraded` у available.
25. **Среднее время доставки — из журнала, не из `updated_at`**:
    `status_history` (переход «Доставлен») минус `created_at`. Доставленные
    без записи журнала (сид-данные) в среднее не попадают — время
    неизвестно; `updated_at` трогают PATCH/события, он бы врал.
26. **Поиск находит и тестовые заказы** (в отличие от отчётов, НЭ8):
    admin-таблица — операционный инструмент, тестовый заказ админ должен
    уметь найти. Дашборд/проблемные/отчёты тестовые исключают везде.
27. **CSV: `;` + русские заголовки + BOM** — файл открывается в русском
    Excel без мастера импорта (запятые есть в адресах, RFC-4180 рвал бы
    колонки). Статусы в CSV — по-русски («Доставлен»), в JSON — значения
    enum, как везде.

## Env-переменные (новых обязательных нет)

```
PROBLEM_CREATED_MINUTES=15    # порог «Создан без курьера» (проблемные)
REPORTS_MAX_PERIOD_DAYS=366  # потолок периода отчёта/CSV (больше — 422)
```

## Итоги

- Тесты: core **369 passed** (было 301, +68: admin 60 + reports 8),
  common 76 passed — не трогались.
- Миграций нет; контракт событий не менялся — метка `contract-change` не
  нужна; core.json перегенерирован: 40 путей, /internal скрыт, версия 0.8.0.
- Корневой `uv.lock` НЕ вложен (как и в прошлый PR): после поднятия версии
  core в pyproject запустите в корне репо `uv lock` и закоммитете его в
  этот PR, иначе CI-шаг `uv lock --check` красный.

---

# CHANGES — заявка курьера при регистрации + 409 на закрытии смены (v0.8.0 → v0.9.0)

Два фикса по репорту фронтендера (Паша). Этот zip — продолжение и ЗАМЕНА
`backend-admin-reports.zip`: внутри полная реализация admin/reports из
v0.8.0 (раздел выше) плюс правки регистрации и смен ниже. Миграций БД нет:
`users.status` — String(20) без CHECK-констрейнта, значение `pending`
ложится без изменения схемы; контракты событий не менялись.

## 1. Регистрация курьера: профиль сразу + статус «Ожидает подтверждения»

Было (репорт): `POST /v1/auth/register` с `role: courier` создавал
пользователя сразу «Активна» и НЕ создавал запись в `core.couriers` — после
входа все курьерские запросы падали с 403 «Courier profile not found»,
approve в админском API был заглушкой. План М1 при этом требовал: «клиент
регистрируется сразу „Активна“, курьер — „Ожидает подтверждения“ и на
курьерские роуты не попадает».

Стало — цикл заявки замкнут (план М1 + репорт):

- **Регистрация** (`identity/repository.create_user`): пользователь
  (`status='pending'`) и профиль `core.couriers` (off, лимит 10) создаются
  ОДНОЙ транзакцией. `courier_id` claim есть уже в токенах регистрации;
  профиль « users без профиля» больше не существует;
- **Логин для `pending` разрешён**: приложение строит экран «Заявка на
  рассмотрении» по `user.status !== 'active'` из `/v1/auth/me`
  (`mobile: isCourierPending`, PendingScreen) — отдельной ручки не нужно;
- **Guard курьерских роутов** (`couriers/api.get_current_courier`): на
  роуты попадает только одобренный курьер. 403 различаются: профиль нет —
  «Courier profile not found» (легаси-токены), заявка/блокировка —
  «Courier not approved (user status: pending|blocked|rejected)». Права
  читаются по БД на каждый запрос — после approve перелогин не нужен;
- **Список заявок** (`admin/repository._pending_couriers_stmt`): role=courier
  И (`status='pending'` ИЛИ легаси `status='active'` без профиля). Легаси-
  заявки, созданные до этой правки, из списка не пропадают — их approve
  создаёт профиль (прежняя семантика), при деплое ни одна заявка не
  теряется;
- **approve — настоящий**: `users.status` → `active` (профиль уже есть);
  легаси — создание профиля. 409 `already_approved` (уже одобрен) /
  `invalid_user_status` (rejected/blocked);
- **reject**: `users.status='rejected'` + удаление созданного регистрацией
  профиля (одной транзакцией; заказов у отклонённого быть не может —
  курьерские роуты закрыты guard-ом). После reject approve невозможен
  (409 `invalid_user_status`) — как и раньше.

## 2. `POST /v1/couriers/shift/end` — 409 при активных заказах

Было (репорт + ревью): смена закрывалась даже с активными заказами —
заказы «зависали» за курьером вне смены, 409 в core.json описан не был.

Решение: **смену нельзя закрыть с активными заказами** (assigned /
picked_up / in_transit) — 409:

```json
{"code": "active_orders_exist", "current_status": "busy",
 "reason": "Courier has 2 active orders; deliver, refuse or reassign
            them before ending the shift", "active_orders": 2}
```

- смена НЕ закрывается, событие `courier.shift_changed` не публикуется;
  сначала довезти/отказаться (до забора)/переназначить, потом закрыть;
- счёт заказов идёт под блокировкой профиля (`FOR UPDATE`): назначение
  (`/internal/orders/{id}/assign`) берёт тот же лок — гонка «назначили
  между проверкой и закрытием» исключена;
- повторный `shift/end` в `off` — по-прежнему 200 без изменений
  (идемпотентность);
- блокировка кнопки в приложении — UX-уровень; контракт защищает инвариант
  для любого клиента (Паша подтверждает: кнопку блокируют «в любом случае»).

## Изменённые файлы (сверх v0.8.0)

| Файл | Что изменилось |
|---|---|
| `app/modules/identity/repository.py` | `create_user`: транзакция «пользователь(pending) + профиль»; `pending` только курьеру |
| `app/modules/identity/service.py`, `api.py` | регистрация: документация нового цикла заявки (OpenAPI description) |
| `app/modules/couriers/repository.py` | `get_user_status` — статус пользователя для guard-а |
| `app/modules/couriers/service.py` | `ShiftConflictError` (409 active_orders_exist); `_set_shift(forbid_active_orders=)`; счёт под локом профиля |
| `app/modules/couriers/api.py` | guard модерации в `get_current_courier` (403 not approved); 409-маппер `_shift_conflict`; общие 403-examples; мёртвые проверки `courier_id is None` в роутах убраны (guard закрывает всё) |
| `app/modules/admin/repository.py` | заявки: `pending` ИЛИ легаси `active` без профиля (список и дашборд) |
| `app/modules/admin/service.py` | approve: включение пользователя (+ создание профиля легаси); reject: удаление профиля одной транзакцией |
| `app/modules/admin/api.py` | описания pending/approve/reject под новый цикл |
| `tests/**` | `seed_courier_profile` включает пользователя (как approve); новый `drop_courier_profile` (легаси-сценарии); переписаны `test_moderation`, `test_shift` (409, guard), `test_available`, `test_orders_cards`, `test_courier_flow`, `test_internal_api`, `test_identity_api` |
| `docs/openapi/core.json` | перегенерирован: register, заявки admin, 403-examples курьерских роутов, `shift/end` +409 |
| `backend/core/pyproject.toml`, `uv.lock` | версия core 0.9.0; `uv lock --check` зелёный |

## Решения, которые стоит проверить на ревью

1. **Guard проверяет статус по БД, а не по JWT**: после approve админом
   курьеру не нужен перелогин. Дополнительный SELECT users.status на
   запрос — осознанная плата (PK-lookup, дёшево).
2. **Легаси-заявки (`active` без профиля) остаются в списке** — при деплое
   на БД с данными заявки не исчезают. Если чистый dev без данных — ветка
   просто не сработает ни разу.
3. **reject удаляет профиль**: `core.couriers` содержит только одобренных
   и ожидающих. У отклонённого заказов быть не может (guard), FK не задет.
4. **`shift/end` в `off` с активными заказами** (возможное легаси-состояние
   из старой БД): повторный вызов — идемпотентный 200, без 409 (перехода
   нет — нечего запрещать).
5. **Логин не фильтрует статусы** (как и раньше): blocked/rejected тоже
   входят и получают свои экраны по `/me`. Блокировка токенов — зона
   identity (см. заметку в v0.8.0), здесь не трогали.
6. **Регистрация `role=admin`** — существующее поведение, вне скоупа
   репорта. Заметка на будущее: публичная саморегистрация админа — дыра,
   стоит закрыть отдельным PR (например, `role` ∈ {client, courier}).

## Итоги

- Тесты: core **376 passed** (было 369; +7 на новый цикл заявки и 409),
  регрессий нет — правки сознательно переписаны под новое поведение.
- Миграций нет; `core.json` перегенерирован (40 путей); `uv.lock` приложен
  (core 0.9.0) — CI `uv lock --check` сразу зелёный.
- Мобильные типы: в `mobile/` выполните `npm run gen:api` —
  `src/shared/api/schema.ts` перегенерируется из нового core.json
  (в zip файлы mobile/ не входят — зона Паши).

---

# CHANGES — минимальная длина пароля 8 (v0.9.0 → v0.9.1)

Один фикс по репорту Паши (замечание №3): сервер требовал 12 символов
(дефолт `PASSWORD_MIN_LENGTH` = 12), приложение и план — 8. Мобильная
zod-схема (`mobile/src/shared/validation.ts`) пускает пароли от 8, подпись
поля на экране регистрации — «Пароль (от 8 символов)», план М1 — «пароль ≥ 8».
Сервер отклонял ввод, который фронт считал валидным. Миграций БД нет: длина
проверяется только при вводе, существующие хэши от неё не зависят.

Замечания №1 (профиль курьера при регистрации + pending) и №2 (409 на
`shift/end`) из того же репорта уже закрыты в v0.9.0 — раздел выше. №4
(устаревший `schema.ts`) — зона mobile: после вливания выполните там
`npm run gen:api` (в этот PR не входит, как и просило ревью).

## Что изменилось

| Файл | Что изменилось |
|---|---|
| `app/config.py` | дефолт `PASSWORD_MIN_LENGTH` 12 → 8 (как в приложении и плане); env-override и fail-fast `>= 8` (OWASP) сохранены |
| `app/modules/identity/schemas.py` | `password`: description с политикой — уходит в core.json и в генерируемые типы фронта; докстринг валидатора обновлён |
| `tests/identity/test_schemas.py` | границы переписаны: валидны `passw0rd` (ровно 8) и `password123` (11 — отклонялось при минимуме 12); невалидны `short1` (6), `secret7` (7), `onlyletters` (11, без цифр), `12345678` (8, без букв) |
| `tests/identity/test_identity_api.py` | + API-тест: регистрация с паролем ровно из 8 символов → 201 |
| `docs/openapi/core.json` | перегенерирован: password description (единственное отличие от v0.9.0; 40 путей, 64 схемы) |
| `backend/core/pyproject.toml`, `uv.lock` | версия core 0.9.1; `uv lock --check` зелёный |

## Решения, которые стоит проверить на ревью

1. **Дефолт 8, а не удаление настройки**: env `PASSWORD_MIN_LENGTH` работает
   как раньше — можно ужесточить до 12 в конкретном окружении, но опуститься
   ниже 8 `validate_config` не даст (OWASP minimum сохранён).
2. **Состав пароля не менялся**: буквы + цифры обязательны, как раньше —
   репорт был про длину, не про состав.
3. **Существующие пароли не затронуты**: минимум действует только на новые
   регистрации/смену пароля; миграций и перехэширования нет.

## Итоги

- Тесты: core **379 passed** (было 376; +2 границы схем, +1 API), регрессий нет.
- `core.json` перегенерирован из кода (`export_openapi.py`), единственный
  diff — description поля password.
- После вливания в `mobile/` выполните `npm run gen:api` — замечание №4
  закроется само (типы перегенерируются из нового core.json).

---

# CHANGES — модуль partners: партнёрская API-интеграция (v0.9.1 → v0.10.0)

M4 (задачи 14–15 плана): регистрация партнёра и тестовый ключ (показ один
раз), создание заказа с идемпотентностью по `external_id`, статус, отмена,
лимит запросов в Redis; пакетное создание до 50, адрес вебхука, перевыпуск
ключа. Заглушки `partners/api.py` v0 удалены — модуль реален целиком.

Контракты `common/event_models.py` НЕ менялись: партнёрские заказы
публикуют существующие события (`order.created`, `order.status_changed`)
со снимком `OrderSnapshot` (source="partner", partner_id заполнен) —
новых событий не появилось, PR идёт без метки contract-change.

## Миграция БД

`0003_partner_api_keys`: `+ partners.webhook_secret` (String(64), nullable)
и комментарий на `partners.api_key` — отныне там sha256-хэш ключа
X-API-Key, сам ключ не хранится. Легаси-строк с открытым ключом в проде
нет (модуль был заглушкой); тестовые сиды с прямым ключом аутентификацию
после миграции не проходят — лечится `POST /v1/partners/key/reissue`.

## Новые файлы

| Файл | Назначение |
|---|---|
| `app/modules/partners/security.py` | генерация ключей (`pk_test_/pk_live_` + 32hex) и секретов вебхука; sha256-хэш ключа |
| `app/modules/partners/rate_limit.py` | лимит ≈100 req/мин: fixed window в Redis, in-memory fallback (как RevocationStore) |
| `alembic/versions/0003_partner_api_keys.py` | webhook_secret + семантика api_key=хэш |
| `tests/partners/conftest.py` | хелперы: регистрация через API, статус партнёра в БД, FakeGeocoder |
| `tests/partners/test_partners_keys.py` | регистрация (хэш в БД, показ один раз), 401/403, перевыпуск: старый ключ умирает, approve → pk_live |
| `tests/partners/test_partners_orders.py` | идемпотентность (200 на повтор, одно событие), is_test (НЭ8), pending→403, геокодинг, батч 50/51/дубль/частичный успех, статусы, отмена, вебхук/склад |
| `tests/partners/test_partners_rate_limit.py` | 429 на исчерпании, квота на невалидные запросы, лимит на партнёра, окно; юнит in-memory лимитера |

## Изменённые файлы

| Файл | Что изменило |
|---|---|
| `app/modules/partners/api.py` | заглушки v0 удалены: `get_current_partner` (401/403 по статусу), `…_rate_limited` (429), все эндпойнты реальные (register, reissue, orders, batch, статус по id/external_id, cancel, webhook, warehouse) |
| `app/modules/partners/schemas.py` | + `PartnerRegisterRequest`, `PartnerKeyResponse`, `ReissueKeyResponse`, `PartnerAddressInput` (координаты опциональны → геокодер), `PartnerOrdersListResponse`, `PartnerStatusResponse`; `is_test` в ответах; webhook_url — только https |
| `app/modules/partners/service.py` | реализация: идемпотентность (проверка external_id + IntegrityError-гонка), is_test по ключу/телу, pending→403 partner_pending, транзакция «строка+журнал+order.created», отмена (FOR UPDATE, до «Забран», order.status_changed), батч с построчным результатом, reissue атомарно |
| `app/modules/partners/repository.py` | get_by_api_key (по хэшу), get_by_id_for_update, get_order_by_external_id/for_update, list_orders (свои, фильтр статусов, пагинация) |
| `app/db/models.py` | `Partner.webhook_secret`; `api_key` — sha256-хэш (комментарий) |
| `app/config.py` | + `PARTNER_RATE_LIMIT` (100), `PARTNER_RATE_WINDOW_SECONDS` (60), `PARTNER_REDIS_URL` (fallback → REVOCATION_REDIS_URL) + валидация в validate_config |
| `app/main.py` | версия 0.10.0; описание партнёрского модуля в OpenAPI; «Заглушки» — убрано |
| `README.md` | секция «Модуль partners (M4)»: эндпойнты, ошибки, ключи, лимит, НЭ8 |
| `pyproject.toml` | версия 0.10.0 |

## Решения, которые стоит проверить на ревью

1. **Лимит считывается после аутентификации и до бизнес-логики** — иначе
   чужим именем можно жечь чужую квоту; тест `test_limit_counts_invalid_…`.
2. **Идемпотентный повтор — 200, не 201**: внешний номер уже существует →
   возвращаем существующий заказ; дубль гонки ловит `uq_orders_partner_external`,
   catch IntegrityError → перечитывание.
3. **Дубли external_id внутри одного батча** не «молча первый» — строка
   `failed` с `duplicate_in_batch`: партнёр должен видеть конфликт.
4. **is_test не снимается телом**: pk_test-ключ создаёт тестовый заказ,
   даже если партнёр прислал `is_test=false` (НЭ8 — ключ решает).
5. **Секрет вебхука хранится открытым текстом** (не хэшем): его читает
   подписывающий notify; хэш, как у api_key, не подходит.
6. **Фиксированное окно лимита**: на стыке окон возможен пик до 2×LIMIT
   за 60 с — осознанное упрощение для «≈100 req/мин».

## Env-переменные (новых обязательных нет)

```
PARTNER_RATE_LIMIT=100            # лимит запросов партнёра в минуту
PARTNER_RATE_WINDOW_SECONDS=60
PARTNER_REDIS_URL=                # пусто → REVOCATION_REDIS_URL → in-memory
```

Зависимостей новых нет (redis уже в pyproject); docker-compose core ничего
нового не требует (Redis уже поднят для отзыва токенов).

## Итоги

- Тесты: core **416 passed** (было 379; +37 партнёрских), регрессий нет.
- `core.json` перегенерирован: +9 путей /v1/partners/* (49 путей всего),
  `/internal` как и раньше скрыт.
- Миграция 0003 идёт и на чистой, и на существующей базе
  (`alembic upgrade head` в Dockerfile при старте).

---

# CHANGES — ревью PR partners: вебхуки, гонки, отмена, rate limiter (v0.10.0 → v0.10.1)

Правка всех замечаний код-ревью ветки backend-partners-0.10.0.

## 1. GET /internal/partners/{id}/webhook — вебхуки заработали

Не было internal-ручки конфига вебхука: notify получал 404, трактовал как
«партнёра нет» и молча пропускал вебхук — ни один вебхук партнёру не уходил.

- `app/modules/partners/internal_api.py` (новый): `GET /internal/partners/{id}/webhook`
  → `{"url": str|null, "secret": str}` — контракт notify
  (`webhooks/partner_client.py`); 404 — только «партнёра нет»; `url=null` —
  вебхук не настроен (пропуск доставки, не ретраи/DLQ). Скрыт из OpenAPI
  (`include_in_schema=False`), без JWT, как остальные `/internal`.
- `alembic/versions/0004_partner_webhook_backfill.py` (новый): легаси-строки
  «webhook_url есть, webhook_secret NULL» получили бы от notify ошибку
  конфигурации (ретраи/DLQ) — бэкфилл выдаёт секрет всем таким строкам
  (64 hex на строку средствами ядра СУБД, без pgcrypto). Идемпотентен.

## 2. Гонка идемпотентного создания — MissingGreenlet → 500

`_insert_order` после `await self.session.rollback()` читал `partner.id`
у истёкшего ORM-объекта → MissingGreenlet → 500 на идемпотентном повторе.
`partner_id` теперь читается в локальную переменную ДО try; перечитывание
существующего заказа идёт по ней. Тесты: прямой прогон IntegrityError-ветки
(`test_service_integrity_branch_after_rollback_no_missing_greenlet`),
повтор через API — 200, дубль в другой сессии отбивается индексом.

## 3. Отмена назначенного партнёрского заказа

`cancel_order`: событие `order.status_changed` собирается без
`courier_user_id` (notify: recipients=0 — курьер не уведомлялся), смена
курьера не пересчитывалась (busy «залипал» при лимите), правило отмены
было продублировано руками. Теперь: `courier_user_id` в снимке (users.id
назначенного курьера — как в `OrderService.cancel_order`), пересчёт
free/busy той же транзакцией (`_recalc_courier_shift`), переход через
статус-машину `transition(old, cancelled, Initiator.PARTNER)`.
Тест: отмена assigned (courier_user_id в событии + busy→free).

## 4. Rate limiter

- Недоступный Redis ронял все партнёрские ручки в 500, хотя описан
  in-memory fallback: `RedisRateLimiter.hit()` ловит ошибку клиента,
  деградирует в memory-счётчик на 30 с (лимит продолжает действовать),
  затем пробует Redis снова. Тесты: падающий Redis → bool (не исключение),
  деградировавший лимитер ограничивает, восстановление после окна.
- Лимит не висел на `PUT /webhook`, `PUT /warehouse`, `POST /key/reissue`:
  все аутентифицированные ручки переведены на `get_current_partner_rate_limited`
  («лимит до бизнес-логики» — на все ручки). Тест: 429 на настройки
  после исчерпания квоты.
- Открытая `POST /register` — без ограничения: простое throttling
  `PARTNER_REGISTER_RATE_LIMIT` (10/мин на процесс, общий счётчик; спам
  по-прежнему отсеивает модерация). Тест: 11-я заявка в минуту — 429.

## 5. Контракт и документация

- `security.py` ссылался на несуществующий `docs/internal-api.md` —
  заменено на фактический источник (модуль notify + websocket.md);
  ту же ссылку в `orders/internal_api.py` и миграции 0003 привёл к
  фактическому источнику контракта.
- `PUT /v1/partners/webhook` отвечал `PartnerKeyResponse` с фиктивными
  строками «(unchanged — shown once at issue)» — теперь отдельная схема
  `PartnerWebhookUpdateResponse` (partner_id, name, status, webhook_url),
  без ключа/секрета вообще.

## Изменённые файлы

| Файл | Что изменило |
|---|---|
| `app/modules/partners/internal_api.py` | НОВЫЙ: internal-ручка конфига вебхука (контракт notify) |
| `alembic/versions/0004_partner_webhook_backfill.py` | НОВЫЙ: бэкфилл webhook_secret для легаси-строк |
| `app/modules/partners/service.py` | гонка: локальный `partner_id`; отмена: статус-машина + courier_user_id + `_recalc_courier_shift` |
| `app/modules/partners/api.py` | лимит на все ручки (`get_current_partner_rate_limited`), throttle register, `PartnerWebhookUpdateResponse` на PUT webhook |
| `app/modules/partners/rate_limit.py` | fallback memory при недоступном Redis (30 с, потом retry), `RegisterRateLimiter` |
| `app/modules/partners/schemas.py` | + `PartnerWebhookUpdateResponse` |
| `app/modules/partners/security.py` | докстринг без ссылки на docs/internal-api.md |
| `app/modules/orders/internal_api.py` | докстринг: источник контрактов — common/events и потребители |
| `app/config.py` | + `PARTNER_REGISTER_RATE_LIMIT` (10) + валидация |
| `app/main.py` | include internal-роутера partners; версия 0.10.1 |
| `pyproject.toml`, `uv.lock` | версия core 0.10.1 |
| `docs/openapi/core.json` | перегенерирован: PartnerWebhookUpdateResponse; 44 пути, 71 схема |
| `README.md` | internal-ручка вебхука, поведение отмены/лимитов, миграция 0004, 431 тест |
| `tests/partners/test_partners_internal_webhook.py` | НОВЫЙ: контракт notify (url/secret, 404, url=null, скрыт из OpenAPI) |
| `tests/partners/test_partners_race.py` | НОВЫЙ: IntegrityError-ветка без MissingGreenlet, повтор 200, дубль отбивается |
| `tests/partners/test_partners_cancel_assigned.py` | НОВЫЙ: отмена assigned — courier_user_id в событии, busy→free |
| `tests/partners/test_partners_rate_limit.py` | + Redis-fallback (падающий клиент), лимит на настройки, throttle register |
| `tests/partners/conftest.py` | autouse-сброс register-throttle между тестами |

- Тесты: core **431 passed** (было 416; +15 ревью-тестов), регрессий нет.
- `core.json` перегенерирован (PUT webhook — PartnerWebhookUpdateResponse),
  `/internal` по-прежнему скрыт.
# CHANGES — дубликат email/телефона при регистрации → 409 (русский detail)

Фикс по репорту: повторная регистрация с занятым email отдавала
`400 "User already exists"` (английский текст), а с занятым телефоном —
необработанный `IntegrityError uq_users_phone` → 500, потому что сервис
проверял только email. Оба случая теперь — `409 Conflict` с понятным
русским `detail`; гонка двух одновременных регистраций тоже даёт 409.

## Что изменилось

| Файл | Что изменилось |
|---|---|
| `app/modules/identity/service.py` | `IdentityConflictError` (→ 409); `register` проверяет и email, и телефон; ловит `IntegrityError` на гонке, делает `rollback()` и мапит `uq_users_email`/`uq_users_phone` в `EMAIL_ALREADY_EXISTS` / `PHONE_ALREADY_EXISTS` |
| `app/modules/identity/repository.py` | + `get_user_by_phone` (предпроверка до INSERT) |
| `app/modules/identity/api.py` | `POST /v1/auth/register`: `IdentityConflictError` → 409; в OpenAPI добавлен ответ 409; description обновлён (пароль ≥ 8, дубликаты → 409) |
| `tests/identity/test_identity_api.py` | тест дубля переписан на 409 + русский detail; добавлены дубль email с новым телефоном, дубль телефона с новым email и 2 теста гонки через `IntegrityError` |
| `docs/openapi/core.json` | перегенерирован (`export_openapi.py`) |
| `mobile/src/shared/api/schema.ts` | перегенерирован (`npm run gen:api`) |
| `mobile/src/shared/api/client.ts` | комментарий: 409-дубликаты регистрации приходят с русским `detail`, показываем как есть |

## Решения, которые стоит проверить на ревью

1. **409 для обоих дублей** — корректно по REST для конфликта с существующим
   ресурсом; старый 400 был временным контрактом. Мобильный `messageFrom`
   уже отдаёт строковый `detail` как есть, а для 409-кодов заказов
   (`code`) по-прежнему работает `CONFLICT_TEXT`.
2. **Гонка закрыта на уровне БД**: предпроверки не гарантируют отсутствие
   дубля между SELECT и INSERT, поэтому `IntegrityError` ловится и
   превращается в тот же 409. После `rollback()` сессия не остаётся в
   сломанном состоянии.
3. **Неизвестный `IntegrityError` пробрасывается дальше** (500), чтобы не
   маскировать другие ограничения под «email/телефон занят».

## Итоги

- Тесты: core **382 passed** (было 379; +3 теста дублей/гонки, один
  переписан с 400 на 409), регрессий нет.
- `core.json` и `mobile/src/shared/api/schema.ts` перегенерированы;
  мобильный `npm run typecheck` зелёный.
