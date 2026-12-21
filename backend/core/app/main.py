"""
Точка входа сервиса core (Ядро).

Подключает все роутеры модулей:
    identity, couriers, orders (+ internal), partners, admin, reports

При старте fail-fast проверяет конфигурацию (app.config.validate_config):
без обязательной env-переменной JWT_SECRET сервис не поднимается —
известный всему миру дефолтный секрет позволял бы подделывать токены.

Lifespan поднимает OutboxRelay (задача 7 плана работ): фоновая задача
забирает неотправленные события из core.outbox_events и публикует их в
exchange delivery.events; после ack строка помечается published_at.
Рестарт контейнера события не теряет (неотправленное останется в таблице)
и не дублирует у потребителей (дедуп по event_id в processed_events).
Без RABBITMQ_URL релей не стартует — сервис работает, события копятся
в outbox и уйдут при следующем старте с настроенным брокером.
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import RABBITMQ_URL, validate_config
from app.modules.admin.routing import close_routing
from app.modules.orders.geocoder import close_geocoder
from app.modules.couriers.positions import close_positions
from app.modules.identity.api import router as identity_router
from app.modules.identity.internal_api import router as identity_internal_router
from app.modules.couriers.api import router as couriers_router
from app.modules.couriers.internal_api import router as couriers_internal_router
from app.modules.orders.api import router as orders_router
from app.modules.orders.internal_api import router as orders_internal_router
from app.modules.partners.api import router as partners_router
from app.modules.partners.internal_api import router as partners_internal_router
from app.modules.admin.api import router as admin_router
from app.modules.reports.api import router as reports_router

log = logging.getLogger(__name__)

# Fail-fast: ConfigError без JWT_SECRET / с некорректными TTL — сервис
# не стартует. Это осознанно (ревью: небезопасный дефолт jwt_secret).
validate_config()

# Логи — в stdout, без print (план работ, задача 17; формат common.logging_setup).
from common.logging_setup import setup_logging  # noqa: E402

setup_logging("core", level=os.environ.get("LOG_LEVEL", "INFO"))


async def _run_outbox_relay() -> None:
    """Жизненный цикл релея: подключение → publish → переподключение.

    connect_robust сам восстанавливает связь после разрыва; если брокер
    недоступен при старте — цикл ниже переподключается каждые 5 секунд,
    пока не поднимется (события в это время ждут в таблице outbox_events).
    Ошибки из OutboxRelay.run_forever (умерший канал/брокер) пробрасываются
    сюда же (ревью: раньше они глотались внутри релея и reconnect-цикл
    не срабатывал) — лог, пауза и ПОЛНОЕ пересоздание подключения с publisher.
    """
    from app.db.models import OutboxEvent
    from app.db.session import AsyncSessionLocal
    from common import messaging
    from common.outbox import OutboxRelay

    while True:
        try:
            connection = await messaging.connect(RABBITMQ_URL)
            publisher = messaging.Publisher(connection)
            await publisher.start()  # идемпотентно объявляет exchange/очереди/DLX
            relay = OutboxRelay(AsyncSessionLocal, OutboxEvent, publisher)
            await relay.run_forever()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("OutboxRelay: broker unavailable, retry in 5 s")
            await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    relay_task: asyncio.Task | None = None
    if RABBITMQ_URL:
        relay_task = asyncio.create_task(_run_outbox_relay(), name="outbox-relay")
        log.info("OutboxRelay started (delivery.events)")
    else:
        log.warning(
            "RABBITMQ_URL is not set — OutboxRelay is NOT running; "
            "events stay in core.outbox_events until the next start with a broker"
        )
    yield
    try:
        if relay_task is not None:
            relay_task.cancel()
            try:
                await relay_task
            except asyncio.CancelledError:
                pass
            log.info("OutboxRelay stopped")
    finally:
        await close_geocoder()
        await close_positions()
        await close_routing()


app = FastAPI(
    title="Курьерская АИС: Ядро",
    version="0.10.1",
    description=(
        "Сервис Ядро: пользователи, курьеры и смены, заказы, партнёры, "
        "администрирование, отчётность.\n\n"
        "Реальная логика (v0.10):\n"
        "- identity: register/login/refresh/logout/me;\n"
        "- orders: создание (заказ + история + order.created одной транзакцией), "
        "карточка, списки (активные/история), PATCH до «Забран», отмена (клиент — "
        "своя до «Забран», админ — любая, кроме «Доставлен»), расчёт "
        "стоимости/ETA (/quote);\n"
        "- назначение и полный цикл статусов: POST /v1/couriers/orders/{id}/status, "
        "отказ курьера (order.released); события публикует OutboxRelay;\n"
        "- смены курьеров: POST /v1/couriers/shift/start|end и GET /v1/couriers/shift "
        "меняют/показывают shift_status (free/busy/ending/off); «Занят/Свободен» "
        "пересчитывается по лимиту активных заказов (по умолчанию 10) при каждой "
        "мутации заказа, публикуется courier.shift_changed; shift/end с активными "
        "заказами ставит ending («заканчивает смену», репорт Макара): новые заказы "
        "не назначаются, а смена закрывается сама, когда довезён последний заказ;\n"
        "- внутренние ручки для dispatch/tracking/notify: couriers/available "
        "(кандидаты автоназначения + флаг degraded — нет свежих координат "
        "из tracking, при недоступности tracking не 500), assign с валидацией "
        "курьера и заказа (200/409/404, FOR UPDATE), pending, participant, "
        "активные заказы курьера, users/{id}/contacts — скрыты из OpenAPI;\n"
        "- admin (M5): заявки курьеров и партнёров (approve/reject), "
        "блокировка/разблокировка (заказы «Назначен» возвращаются в «Создан»), "
        "ручное переназначение (auto_assign_disabled, ФТ-44), проблемные заказы, "
        "дашборд, поиск по номеру/телефону/адресу, история заказа;\n"
        "- reports (M6): агрегаты за период и CSV с UTF-8 BOM — только по "
        "не-тестовым заказам (НЭ8);\n"
        "- partners (M4): регистрация (заявка pending + тестовый ключ, "
        "показывается один раз; в БД — sha256-хэш), создание заказа "
        "(идемпотентность по (partner_id, external_id): повтор — 200 с тем же "
        "заказом), пакетное создание до 50 с построчным результатом, статус/"
        "списки/отмена партнёром (до «Забран», Initiator.PARTNER), вебхук-url "
        "(только https) и склад, перевыпуск ключа атомарно; аутентификация "
        "по X-API-Key: заблокированный — 403, лимит ≈100 req/мин — 429; "
        "тестовый ключ (pk_test_*) → is_test=true — заказ не назначается "
        "курьерам и не попадает в отчёты (НЭ8);\n"
        "- courier_user_id (users.id) во всех событиях с курьером и "
        "previous_courier_user_id в order.released — для notify.\n\n"
        "Заглушек нет. Геопозиция курьера — сервис tracking "
        "(POST /v1/tracking/points)."
    ),
    lifespan=lifespan,
)

# CORS: разрешаем фронту (admin-web, mobile) дёргать API.
# В проде Nginx проксирует /v1/* на core; в dev — фронт ходит напрямую.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # в проде сузить до конкретных доменов
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(identity_router)
app.include_router(identity_internal_router)  # /internal/users/{id}/contacts — скрыт из OpenAPI
app.include_router(couriers_router)
app.include_router(couriers_internal_router)  # /internal/couriers/available — скрыт из OpenAPI
app.include_router(orders_router)
app.include_router(orders_internal_router)   # /internal/* — скрыт из OpenAPI
app.include_router(partners_router)
app.include_router(partners_internal_router)  # /internal/partners/{id}/webhook — скрыт из OpenAPI (контракт notify)
app.include_router(admin_router)
app.include_router(reports_router)


@app.get("/health", tags=["service"])
def health() -> dict:
    return {"service": "core", "status": "ok"}
