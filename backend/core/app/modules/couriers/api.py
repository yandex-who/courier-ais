"""Слой API модуля couriers: курьеры и смены.

Реальные эндпойнты: POST /v1/couriers/shift/start|end и GET /v1/couriers/shift
(смена: shift_status в БД меняется и публикуется courier.shift_changed одной
транзакцией; статусы free/busy пересчитываются по лимиту активных заказов —
shift_rules.py), GET /v1/couriers/orders (активные заказы курьера),
GET /v1/couriers/orders/{order_id} (карточка назначенного заказа),
POST /v1/couriers/orders/{order_id}/refuse (отказ → заказ обратно в «Создан»,
событие order.released) и POST /v1/couriers/orders/{order_id}/status
(«Забран»/«В пути»/«Доставлен» → order.status_changed). Мутации заказа
выполняет модуль orders (он — единственный, кто меняет заказ, см. README):
роуты couriers только идентифицируют профиль и делегируют OrderService.
Внутренняя ручка /internal/couriers/available (очередь кандидатов для
автоназначения dispatch) живёт в couriers/internal_api.py; свежесть
координат кандидатов проверяет tracking-клиент positions.py (degraded-поле,
не 500 — задача 10). Заглушек в этом модуле больше нет: геопозиция курьера —
зона ответственности tracking (POST /v1/tracking/points), «принять заказ»
не входит в статус-машину (кнопка мобильного клиента: назначенный заказ
уже готов к работе, первый статус — «Забран»).

Ревью: STUB_COURIER_ID удалён. Идентификация курьера двухступенчатая:
claim courier_id из JWT (id профиля core.couriers; identity кладёт его при
выпуске токена) + DB-fallback по couriers.user_id для старых токенов.

Guard модерации (репорт Паши): регистрация курьера теперь создаёт заявку —
профиль core.couriers + users.status='pending' («Ожидает подтверждения»).
До одобрения админом все курьерские роуты отвечают 403 — get_current_courier
проверяет users.status по БД (план М1: «курьер — „Ожидает подтверждения“ и
на курьерские роуты не попадает»). По БД, а не по JWT — чтобы после
approve перелогиниваться было не нужно.

401-логика общая с identity: app/dependencies.py (auto_error=False + ручной 401).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import Role, ShiftStatus
from app.db.models import Order
from app.dependencies import get_db_session, get_token_data, revocation_store
from app.modules.couriers.schemas import (
    CourierOrderResponse,
    CourierOrdersListResponse,
    EndShiftResponse,
    RefuseOrderRequest,
    ShiftStatusResponse,
    StartShiftResponse,
    UpdateOrderStatusRequest,
)
from app.modules.couriers.service import CourierService, ShiftConflictError
from app.modules.orders.service import (
    AccessDeniedError,
    OrderNotFoundError,
    OrderService,
    StatusConflictError,
)

router = APIRouter(prefix="/v1/couriers", tags=["couriers"])

# Общий 403-ответ курьерских роутов: три причины (роль / профиль / заявка).
_COURIER_403 = {
    "description": "Роль не COURIER, у курьера нет профиля в `core.couriers` "
                   "или заявка не одобрена (`users.status != 'active'`)",
    "content": {
        "application/json": {
            "examples": {
                "profile_not_found": {
                    "summary": "Профиля нет (легаси-токен без профиля)",
                    "value": {"detail": "Courier profile not found"},
                },
                "not_approved": {
                    "summary": "Заявка ждёт одобрения админом",
                    "value": {"detail": "Courier not approved (user status: pending)"},
                },
                "blocked": {
                    "summary": "Доступ закрыт админом",
                    "value": {"detail": "Courier not approved (user status: blocked)"},
                },
            }
        }
    },
}


async def get_current_courier(
    token_data=Depends(get_token_data),
    db: AsyncSession = Depends(get_db_session),
) -> tuple[int, int]:
    """
    (user_id, courier_id) из проверенного токена курьера; guard модерации.

    courier_id — id профиля в core.couriers: из claim-а токена (ревью:
    STUB_COURIER_ID → TokenData.courier_id), при отсутствии claim-а —
    из БД по couriers.user_id (DB-fallback для старых токенов).

    Guard (репорт Паши): заявка курьера регистрируется сразу с профилем,
    но со `users.status='pending'`. Пока админ не одобрил (или
    заблокировал/отклонил) — 403: на курьерские роуты попадает только
    одобренный курьер (план М1). Права читаются из БД на каждый запрос:
    после approve перелогиниваться не нужно.

    Raises:
        HTTPException 403: роль токена не COURIER; профиля нет;
        заявка не одобрена (users.status != 'active')
    """
    role_value = (
        token_data.role.value if hasattr(token_data.role, "value") else token_data.role
    )
    if role_value != Role.COURIER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Courier role required",
        )

    service = CourierService(db)
    courier_id = token_data.courier_id
    if courier_id is None:
        # DB-fallback: токен без courier_id claim (старый формат).
        courier_id = await service.get_profile_id_by_user_id(token_data.user_id)
    if courier_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Courier profile not found",
        )

    user_status = await service.get_user_status(token_data.user_id)
    if user_status != "active":
        # pending — заявка на модерации; rejected/blocked — доступ закрыт.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Courier not approved (user status: {user_status})",
        )

    return token_data.user_id, courier_id


# ============== Маппинг ORM → ответ курьеру ==============

def _courier_card(order: Order) -> CourierOrderResponse:
    """Карточка назначенного заказа из ORM-объекта.

    JSONB-колонки соответствуют схемам из orders.schemas / common.event_models:
    recipient {name, phone}, pickup/dropoff {text, lat, lon}.
    lat/lon — координаты dropoff (куда везти, для навигации в мобилке).
    """
    return CourierOrderResponse(
        id=order.id,
        status=order.status,
        recipient_name=order.recipient.get("name", ""),
        recipient_phone=order.recipient.get("phone", ""),
        pickup_text=order.pickup.get("text", ""),
        dropoff_text=order.dropoff.get("text", ""),
        lat=order.dropoff.get("lat", 0.0),
        lon=order.dropoff.get("lon", 0.0),
    )


# ============== Смены (реальные: shift_status в БД + событие) ==============

@router.get(
    "/shift",
    response_model=ShiftStatusResponse,
    summary="Текущая смена курьера",
    description="""Статус смены (free/busy/off) и счётчик активных заказов —
для экрана переключателя смены (восстановление состояния после старта
приложения без повторного «щелчка» сменой). Требуется Bearer JWT роли COURIER
и одобренная заявка курьера.

**Коды HTTP:** `401` — токен не передан/невалиден, `403` — роль не COURIER,
профиля нет или заявка не одобрена (users.status != 'active').
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: _COURIER_403,
    },
)
async def get_shift(
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> ShiftStatusResponse:
    """free/busy/off + счётчик активных заказов из БД."""
    _, courier_id = courier
    service = CourierService(db)
    try:
        profile, active_orders = await service.get_shift(courier_id)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    return ShiftStatusResponse(
        courier_id=profile.id,
        shift_status=profile.shift_status,
        active_orders=active_orders,
        max_active_orders=profile.max_active_orders,
    )


@router.post(
    "/shift/start",
    response_model=StartShiftResponse,
    summary="Открыть смену",
    description="""Курьер выходит на смену: `shift_status` в БД меняется на
`free`, публикуется `courier.shift_changed` (той же транзакцией). После этого
курьер виден в `/internal/couriers/available` для автоназначения, пока не
заполнит лимит активных заказов. Повторный вызов в статусе `free` — 200 без
изменений и без события (идемпотентно). Если курьер вышел на смену с полным
лимитом — ответ вернёт `busy`-статус пересчитанный по счётчику активных
заказов (мобильный экран показывает счётчик из этого же ответа).

**Коды HTTP:** `401` — токен не передан/невалиден, `403` — роль не COURIER,
профиля нет или заявка не одобрена (users.status != 'active').
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: _COURIER_403,
    },
)
async def start_shift(
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> StartShiftResponse:
    """free = «на смене, свободен» — курьер попадает в очередь кандидатов."""
    _, courier_id = courier
    service = CourierService(db)
    try:
        profile = await service.start_shift(courier_id)
        active_orders = await service.orders.count_active_by_courier(profile.id)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    return StartShiftResponse(
        courier_id=profile.id,
        shift_status=profile.shift_status,
        active_orders=active_orders,
        max_active_orders=profile.max_active_orders,
        started_at=datetime.now(timezone.utc),
    )


@router.post(
    "/shift/end",
    response_model=EndShiftResponse,
    summary="Закрыть смену",
    description="""Курьер уходит со смены: `shift_status` в БД меняется на
`off`, публикуется `courier.shift_changed` (той же транзакцией).
Автоназначение перестаёт предлагать этому курьеру новые заказы
(`/internal/couriers/available` его не возвращает).

**Со сменой нельзя уйти с активными заказами** (`assigned` / `picked_up` /
`in_transit`): 409 `active_orders_exist` — сначала довезти заказы (или
отказаться до забора, либо администратор переназначает), затем закрыть
смену. Кнопку в приложении при активных заказах блокируют и так — контракт
защищает инвариант независимо от клиента. Повторный вызов в статусе `off`
— 200 без изменений и без события (идемпотентность).

**Коды HTTP:** `401` — токен не передан/невалиден, `403` — роль не COURIER,
профиля нет или заявка не одобрена (users.status != 'active'), `409` —
у курьера есть активные заказы.
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: _COURIER_403,
        409: {
            "description": "У курьера есть активные заказы — смену закрывать "
                           "нельзя, статус смены не меняется",
            "content": {
                "application/json": {
                    "example": {
                        "code": "active_orders_exist",
                        "current_status": "busy",
                        "reason": "Courier has 2 active orders; deliver, refuse "
                                  "or reassign them before ending the shift",
                        "active_orders": 2,
                    }
                }
            },
        },
    },
)
async def end_shift(
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> EndShiftResponse:
    """off — вне смены: с активными заказами смену закрыть нельзя (409)."""
    _, courier_id = courier
    service = CourierService(db)
    try:
        profile = await service.end_shift(courier_id)
        active_orders = await service.orders.count_active_by_courier(profile.id)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except ShiftConflictError as e:
        return _shift_conflict(e)
    return EndShiftResponse(
        courier_id=profile.id,
        shift_status=profile.shift_status,
        active_orders=active_orders,
        max_active_orders=profile.max_active_orders,
        ended_at=datetime.now(timezone.utc),
    )


# ============== Заказы курьера (реальная логика) ==============

@router.get(
    "/orders",
    response_model=CourierOrdersListResponse,
    summary="Назначенные заказы курьера",
    description="""
Активные заказы текущего курьера (assigned / picked_up / in_transit),
новые сверху. Требуется Bearer JWT с ролью COURIER и одобренная заявка.

**Коды HTTP:** `401` — токен не передан/невалиден, `403` — роль не COURIER,
профиля нет или заявка не одобрена (users.status != 'active').
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: _COURIER_403,
    },
)
async def list_courier_orders(
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> CourierOrdersListResponse:
    """Активные заказы, назначенные профилю текущего курьера."""
    _, courier_id = courier
    service = CourierService(db)
    try:
        orders = await service.list_assigned_orders(courier_id)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    return CourierOrdersListResponse(
        items=[_courier_card(o) for o in orders],
        total=len(orders),
    )


@router.get(
    "/orders/{order_id}",
    response_model=CourierOrderResponse,
    summary="Карточка заказа (только для назначенного курьера)",
    description="""
Возвращает карточку заказа только если он назначен текущему курьеру.
Требуется Bearer JWT с ролью COURIER.

**Правила доступа:**
- Курьер видит только заказы, назначенные его профилю. Профиль берётся из
  claim `courier_id` JWT (ревью: STUB_COURIER_ID → TokenData.courier_id),
  для старых токенов — из БД по `couriers.user_id`;
- Статус не ограничивает чтение: карточка доступна и до забора, и в пути,
  и после доставки (при отказе/снятии `courier_id` обнуляется и заказ сам
  перестаёт быть видимым);
- lat/lon в ответе — координаты dropoff (куда везти, для навигации в мобилке).

**Коды HTTP:**
- `401 Unauthorized` — токен не передан, недействителен или отозван
- `403 Forbidden` — роль токена не COURIER, у курьера нет профиля в
`core.couriers`, либо заявка ещё не одобрена (users.status != 'active')
- `404 Not Found` — заказ не существует или не назначен курьеру
(существование чужих заказов не раскрываем)
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: _COURIER_403,
        404: {
            "description": "Заказ не существует или не назначен курьеру",
            "content": {"application/json": {
                "example": {"detail": "Order not found"}}},
        },
    },
)
async def get_courier_order(
    order_id: int,
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> CourierOrderResponse:
    """Карточка заказа, назначенного курьеру (читается из core.orders)."""
    _, courier_id = courier
    service = CourierService(db)
    try:
        order = await service.get_assigned_order(order_id, courier_id)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except OrderNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Order not found"
        )
    return _courier_card(order)


# ============== Действия с заказами ==============

def _conflict(e: StatusConflictError) -> JSONResponse:
    """409 с телом {code, current_status, reason} — как в /internal-контракте."""
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": e.code,
            "current_status": e.current_status.value
            if hasattr(e.current_status, "value")
            else e.current_status,
            "reason": e.reason,
        },
    )


def _shift_conflict(e: ShiftConflictError) -> JSONResponse:
    """409 при закрытии смены: {code, current_status, reason, active_orders}.

    current_status — текущий статус смены (free/busy), а не заказа: конфликт
    в том, что смена ещё в работе. Формат тела — контракт 409-х ядра,
    активные заказы считаем в active_orders (репорт Паши: приложение
    показывает счётчик на экране смены)."""
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": e.code,
            "current_status": e.current_status.value
            if hasattr(e.current_status, "value")
            else e.current_status,
            "reason": str(e),
            "active_orders": e.active_orders,
        },
    )


def _order_404() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Order not found"
    )


@router.post(
    "/orders/{order_id}/refuse",
    response_model=CourierOrderResponse,
    summary="Отказаться от заказа (до забора)",
    description="""Курьер отказывается от назначенного заказа с обязательным
комментарием: заказ возвращается в `created`, курьер сбрасывается
(`ReleaseOrder`), публикуется `order.released` с previous_courier_id —
dispatch переназначит. Отказ возможен только до «Забран» (после — 409).

**Коды HTTP:** `401` — токен, `403` — роль не COURIER, профиля нет или
заявка не одобрена, `404` — заказ не назначен курьеру, `409` — заказ уже «Забран»/в пути.
""",
    responses={
        409: {
            "description": "Отказ недоступен: заказ уже «Забран» и далее",
            "content": {"application/json": {
                "example": {
                    "code": "order_not_refusable",
                    "current_status": "picked_up",
                    "reason": "Refuse is allowed only before pickup",
                }}},
        },
    },
)
async def refuse_order(
    order_id: int,
    req: RefuseOrderRequest,
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> CourierOrderResponse:
    """Отказ курьера — через orders-сервис (модуль orders меняет заказ)."""
    user_id, courier_id = courier
    service = OrderService(db)
    try:
        order = await service.release_order(
            order_id, courier_id, req.reason, initiator_id=user_id
        )
    except OrderNotFoundError:
        raise _order_404()
    except StatusConflictError as e:
        return _conflict(e)  # type: ignore[return-value]
    return _courier_card(order)


@router.post(
    "/orders/{order_id}/status",
    response_model=CourierOrderResponse,
    summary="Обновить статус заказа курьером",
    description="""Курьер переводит СВОЙ заказ по статус-машине:
PICKED_UP («Забран») → IN_TRANSIT («В пути») → DELIVERED («Доставлен»).
Пропуск перехода — 409; время фиксирует сервер; история — с инициатором
«Курьер»; событие `order.status_changed` уходит в той же транзакции, что
и изменение заказа.

**Коды HTTP:** `401` — токен, `403` — роль не COURIER, профиля нет или
заявка не одобрена, `404` — заказ не назначен курьеру, `409` — недопустимый переход.
""",
    responses={
        409: {
            "description": "Недопустимый переход (пропуск статуса / из конечного)",
            "content": {"application/json": {
                "example": {
                    "code": "invalid_transition",
                    "current_status": "assigned",
                    "reason": "Переход 'assigned' → 'delivered' не разрешён",
                }}},
        },
    },
)
async def update_order_status(
    order_id: int,
    req: UpdateOrderStatusRequest,
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> CourierOrderResponse:
    """Смена статуса курьером — через orders-сервис (меняет заказ только он)."""
    user_id, courier_id = courier
    service = OrderService(db)
    try:
        order = await service.set_status_by_courier(
            order_id, courier_id, req.target_status, user_id
        )
    except OrderNotFoundError:
        raise _order_404()
    except StatusConflictError as e:
        return _conflict(e)  # type: ignore[return-value]
    return _courier_card(order)
