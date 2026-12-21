"""
Слой API модуля partners (M4 — задачи 14–15): HTTP-маршруты /v1/partners/*.

Аутентификация — по заголовку X-API-Key (не JWT: партнёр — внешняя ИС,
не пользователь). Заглушки v0 убраны: ключ проверяется по БД (sha256-хэш),
лимит ≈100 req/мин считается до бизнес-логики, идемпотентность — по
(partner_id, external_id).

Ошибки контракта:
- 401 invalid_api_key — ключ не передан / неверного формата / не найден;
- 403 partner_blocked / partner_rejected / partner_pending — заблокирован,
  отклонён, или pending пытается создать РАБОЧИЙ заказ (тестовые можно);
- 429 rate_limit_exceeded — исчерпан лимит запросов в минуту;
- 404 not_found — чужой заказ (свой/чужой не раскрываем);
- 409 {code, reason} — дубль имени, недопустимый переход при отмене;
- 422 — валидация тела (в т.ч. батч > 50 — на уровне схемы).

Регистрация (POST /v1/partners/register) открытая: спам-заявки отсеет
модерация (approve/reject в /v1/admin/partners/*, M5).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import PARTNER_RATE_LIMIT, PARTNER_REGISTER_RATE_LIMIT
from app.dependencies import get_db_session
from app.modules.orders.geocoder import (
    DispatchGeocoder,
    GeocodeNotFoundError,
    GeocoderUnavailableError,
    get_geocoder,
)
from app.modules.partners.rate_limit import (
    RateLimiter,
    RegisterRateLimiter,
    create_rate_limiter,
)
from app.modules.partners.repository import PartnerRepository
from app.modules.partners.schemas import (
    PartnerBatchCreateRequest,
    PartnerBatchCreateResponse,
    PartnerCancelRequest,
    PartnerKeyResponse,
    PartnerOrderCreateRequest,
    PartnerOrderResponse,
    PartnerOrdersListResponse,
    PartnerRegisterRequest,
    PartnerStatusResponse,
    PartnerWebhookUpdateResponse,
    ReissueKeyResponse,
    WarehouseUpdateRequest,
    WebhookUpdateRequest,
)
from app.modules.partners.security import parse_api_key
from app.modules.partners.service import PartnerError, PartnerService
from app.db.models import Partner

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/partners", tags=["partners"])

# Один лимитер на процесс: Redis (если настроен) или in-memory.
# Недоступность Redis по ходу работы деградирует в memory (не 500).
rate_limiter: RateLimiter = create_rate_limiter()

# Throttling открытой регистрации: общий счётчик (ревью PR).
register_rate_limiter: RegisterRateLimiter = RegisterRateLimiter()

# Строковые статусы партнёра (словарь — app/db/models.py).
_PARTNER_BLOCKED = "blocked"
_PARTNER_REJECTED = "rejected"


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "ApiKey"},
    )


def _forbidden(code: str, reason: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": code, "reason": reason},
    )


async def get_current_partner(
    x_api_key: str | None = Header(
        None, alias="X-API-Key", examples=["pk_test_c0ffee…"]
    ),
    db: AsyncSession = Depends(get_db_session),
) -> tuple[Partner, str]:
    """Партнёр по X-API-Key: 401/403 до любой бизнес-логики.

    Порядок проверок (задача 14: «X-API-Key (заблокированный — 403)»):
    1. заголовок есть, формат pk_test_*/pk_live_* — иначе 401;
    2. хэш ключа найден в БД — иначе 401 (неотличимо от «нет такого»);
    3. статус партнёра: blocked/rejected — 403. pending — допущен
       (создаёт только тестовые заказы, сервис проверит is_test).
    Возвращает (partner, raw_key): тип ключа нужен сервису для is_test.
    """
    if not x_api_key:
        raise _unauthorized("X-API-Key header is required")
    prefix, _hex = parse_api_key(x_api_key)
    if not prefix:
        raise _unauthorized("Invalid X-API-Key format (expected pk_test_/pk_live_ key)")
    repo = PartnerRepository(db)
    partner = await repo.get_by_api_key(x_api_key)
    if partner is None:
        raise _unauthorized("Invalid API key")
    if partner.status == _PARTNER_BLOCKED:
        raise _forbidden("partner_blocked", "Partner is blocked")
    if partner.status == _PARTNER_REJECTED:
        raise _forbidden("partner_rejected", "Partner application was rejected")
    return partner, x_api_key


async def get_current_partner_rate_limited(
    pair: tuple[Partner, str] = Depends(get_current_partner),
) -> tuple[Partner, str]:
    """Ключ + лимит запросов (задача 14): ≈100 req/мин, сверх — 429.

    Лимит считается ПОСЛЕ аутентификации (иначе DoS чужим именем) и ДО
    бизнес-логики: даже невалидный запрос тела расходует квоту.

    Ревью PR: решение «лимит до бизнес-логики» распространено на ВСЕ
    аутентифицированные ручки партнёра (webhook/warehouse/reissue/
    статусы), не только на заказы.
    """
    partner, raw_key = pair
    allowed = await rate_limiter.hit(partner.id)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "rate_limit_exceeded",
                "reason": f"More than {PARTNER_RATE_LIMIT} requests per minute",
            },
        )
    return partner, raw_key


def _get_service(
    db: AsyncSession = Depends(get_db_session),
    geocoder: DispatchGeocoder = Depends(get_geocoder),
) -> PartnerService:
    return PartnerService(db, geocoder)


def _partner_error(e: PartnerError) -> HTTPException:
    """PartnerError → HTTPException с телом {code, message}."""
    return HTTPException(status_code=e.http_status, detail={"code": e.code, "message": e.message})


def _geocode_error(exc: GeocodeNotFoundError | GeocoderUnavailableError) -> HTTPException:
    """Как в orders: 422 — адрес не геокодирован, 503 — dispatch недоступен."""
    if isinstance(exc, GeocodeNotFoundError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "address_not_geocoded",
                "message": "Адрес не определён. Укажите точку на карте.",
            },
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Geocoder service is unavailable",
    )


# =====================================================================
# Регистрация и ключи
# =====================================================================

@router.post(
    "/register",
    response_model=PartnerKeyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация партнёра (заявка + тестовый ключ)",
    description="""
Создаёт заявку партнёра в статусе `pending` и выдаёт ТЕСТОВЫЙ ключ
`pk_test_…` + секрет вебхука — оба показываются РОВНО один раз, в этом
ответе: ключ сохраняется только у партнёра, в БД остаётся sha256-хэш.

Пока заявка не одобрена админом (`POST /v1/admin/partners/{id}/approve`,
M5), партнёр может создавать только тестовые заказы (is_test=true).
После одобрения перевыпуск ключа (`POST /v1/partners/key/reissue`) даёт
рабочий ключ `pk_live_…`.

webhook_url — только https.
""",
)
async def register_partner(
    req: PartnerRegisterRequest,
    service: PartnerService = Depends(_get_service),
) -> PartnerKeyResponse:
    # Throttling открытой ручки (ревью PR): до 10 заявок/мин на процесс —
    # автопролив бессмысленного спама отсекается здесь, содержательный
    # фильтр остаётся за модерацией (approve/reject, M5).
    if not await register_rate_limiter.hit(0):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "rate_limit_exceeded",
                "reason": (
                    "Too many registration requests per minute "
                    f"(> {PARTNER_REGISTER_RATE_LIMIT}); spam is also filtered "
                    "by moderation"
                ),
            },
        )
    try:
        partner, raw_key, webhook_secret = await service.register_partner(
            req.name, req.webhook_url
        )
    except PartnerError as e:
        raise _partner_error(e) from e
    return PartnerKeyResponse(
        partner_id=partner.id,
        name=partner.name,
        status=partner.status,
        api_key=raw_key,
        webhook_secret=webhook_secret,
    )


@router.post(
    "/key/reissue",
    response_model=ReissueKeyResponse,
    summary="Перевыпуск ключа (атомарно)",
    description="""
Старый ключ и секрет вебхука умирают в тот же момент. Новый ключ
наследует тип по статусу партнёра: pending — `pk_test_…`, active —
`pk_live_…`. Показывается РОВНО один раз — в этом ответе; скопируйте.

Аутентификация — по ещё живому старому ключу.
""",
)
async def reissue_key(
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> ReissueKeyResponse:
    partner, _old_key = pair
    partner, raw_key, webhook_secret = await service.reissue_key(partner)
    return ReissueKeyResponse(
        partner_id=partner.id,
        name=partner.name,
        status=partner.status,
        api_key=raw_key,
        webhook_secret=webhook_secret,
    )


# =====================================================================
# Заказы (задача 14)
# =====================================================================

@router.post(
    "/orders",
    response_model=PartnerOrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать заказ от партнёра (идемпотентно по external_id)",
    description="""
Повторный запрос с тем же `external_id` возвращает СОЗДАННЫЙ РАНЕЕ заказ
(200, не 201) — дубля не создаёт (уникальный индекс `(partner_id,
external_id)`).

Ключ `pk_test_…` (или `is_test=true`) создаёт тестовый заказ: он не
назначается курьерам и не попадает в отчёты (НЭ8).

Адреса: если `lat`/`lon` не переданы — координаты подбирает геокодер;
адрес не определён — 422 `address_not_geocoded`.

Партнёр в `pending` может создавать только тестовые заказы: рабочий
запрос (pk_live + is_test=false) — 403 `partner_pending`.
""",
)
async def create_partner_order(
    req: PartnerOrderCreateRequest,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> PartnerOrderResponse:
    partner, raw_key = pair
    try:
        order, created = await service.create_order(partner, raw_key, req)
    except (GeocodeNotFoundError, GeocoderUnavailableError) as e:
        raise _geocode_error(e) from e
    except PartnerError as e:
        raise _partner_error(e) from e
    # Идемпотентный повтор — 200: клиент видит «уже создан», не дубль.
    if not created:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=PartnerOrderResponse(
                id=order.id,
                external_id=order.external_id or "",
                status=order.status,
                is_test=order.is_test,
                created_at=order.created_at,
            ).model_dump(mode="json"),
        )
    return PartnerOrderResponse(
        id=order.id,
        external_id=order.external_id or "",
        status=order.status,
        is_test=order.is_test,
        created_at=order.created_at,
    )


@router.post(
    "/orders/batch",
    response_model=PartnerBatchCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Пакетное создание заказов (до 50)",
    description="""
Построчный результат: `created` + `failed` (external_id, код, причина);
частичный успех допустим. Батч больше 50 — 422 целиком (схема запроса).
Дубли `external_id` внутри одного батча — в `failed` c кодом
`duplicate_in_batch`. Идемпотентные повторы (уже созданные external_id) —
в `created`, как успешные строки.
""",
)
async def batch_create_partner_orders(
    req: PartnerBatchCreateRequest,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> PartnerBatchCreateResponse:
    partner, raw_key = pair
    return await service.create_batch(partner, raw_key, req.orders)


@router.get(
    "/orders",
    response_model=PartnerOrdersListResponse,
    summary="Свои заказы (активные / история / все)",
)
async def list_partner_orders(
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
    active: bool = Query(False, description="только активные"),
    history: bool = Query(False, description="только завершённые"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> PartnerOrdersListResponse:
    partner, _raw_key = pair
    orders, total = await service.list_orders(
        partner,
        active_only=active,
        history_only=history,
        page=page,
        page_size=page_size,
    )
    return PartnerOrdersListResponse(
        items=[
            PartnerOrderResponse(
                id=o.id,
                external_id=o.external_id or "",
                status=o.status,
                is_test=o.is_test,
                created_at=o.created_at,
            )
            for o in orders
        ],
        total=total,
    )


@router.get(
    "/orders/{order_id}",
    response_model=PartnerStatusResponse,
    summary="Статус заказа по id",
)
async def get_partner_order(
    order_id: int,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> PartnerStatusResponse:
    partner, _raw_key = pair
    try:
        order = await service.get_order_by_id(partner, order_id)
    except PartnerError as e:
        raise _partner_error(e) from e
    return PartnerStatusResponse(
        id=order.id,
        external_id=order.external_id or "",
        status=order.status,
        is_test=order.is_test,
        created_at=order.created_at,
    )


@router.get(
    "/orders/external/{external_id}",
    response_model=PartnerStatusResponse,
    summary="Статус заказа по external_id (интеграционный поллинг)",
    description="Основная ручка опроса статуса внешней ИС: она знает только свой external_id.",
)
async def get_partner_order_by_external(
    external_id: str,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> PartnerStatusResponse:
    partner, _raw_key = pair
    try:
        order = await service.get_order_by_external_id(partner, external_id)
    except PartnerError as e:
        raise _partner_error(e) from e
    return PartnerStatusResponse(
        id=order.id,
        external_id=order.external_id or "",
        status=order.status,
        is_test=order.is_test,
        created_at=order.created_at,
    )


@router.post(
    "/orders/{order_id}/cancel",
    response_model=PartnerStatusResponse,
    summary="Отменить заказ (партнёром)",
    description="""
Отмена своего заказа в статусах `created`/`assigned` (до «Забран»),
причина обязательна. После «Забран» — 409 `invalid_transition`.
Чужой заказ — 404.
""",
)
async def cancel_partner_order(
    order_id: int,
    req: PartnerCancelRequest,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> PartnerStatusResponse:
    partner, _raw_key = pair
    try:
        order = await service.cancel_order(partner, order_id, req.reason)
    except PartnerError as e:
        raise _partner_error(e) from e
    return PartnerStatusResponse(
        id=order.id,
        external_id=order.external_id or "",
        status=order.status,
        is_test=order.is_test,
        created_at=order.created_at,
    )


# =====================================================================
# Настройки (задача 15)
# =====================================================================

@router.put(
    "/webhook",
    response_model=PartnerWebhookUpdateResponse,
    summary="Обновить URL вебхука",
    description="Только https. Сам секрет подписи не меняется — только URL, куда шлёт notify.",
)
async def update_webhook(
    req: WebhookUpdateRequest,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> PartnerWebhookUpdateResponse:
    partner, _raw_key = pair
    updated = await service.update_webhook(partner, req.webhook_url)
    # Ревью PR: никакого «фиктивного» ключа в ответе — ключ/секрет
    # показываются один раз при выдаче; здесь — только подтверждение
    # настройки (кто, статус, куда теперь шлёт notify).
    return PartnerWebhookUpdateResponse(
        partner_id=updated.id,
        name=updated.name,
        status=updated.status,
        webhook_url=updated.webhook_url,
    )


@router.put(
    "/warehouse",
    summary="Обновить адрес склада по умолчанию",
)
async def update_warehouse(
    req: WarehouseUpdateRequest,
    pair: tuple[Partner, str] = Depends(get_current_partner_rate_limited),
    service: PartnerService = Depends(_get_service),
) -> dict:
    partner, _raw_key = pair
    updated = await service.update_warehouse(partner, req.warehouse.model_dump())
    return {
        "status": "ok",
        "partner_id": updated.id,
        "warehouse": updated.default_warehouse,
    }
