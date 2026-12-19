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
