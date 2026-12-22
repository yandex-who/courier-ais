"""
Слой API модуля admin (M5 — задачи 12–13 плана): HTTP-маршруты /v1/admin/*.

Все эндпойнты требуют Bearer JWT роли admin (get_current_admin из
app/dependencies.py): без токена — 401, не админу — 403. Заглушек больше
нет. Отмена заказа админом — POST /v1/orders/{id}/cancel (модуль orders
уже допускает роль admin на любом статусе, кроме «Доставлен»): дубля здесь
нет намеренно, admin-web зовёт её с админским токеном.

Ошибки:
- 404 — объект модерации (заявка/пользователь/партнёр/заказ) не найден;
- 409 {code, current_status, reason} — конфликт статуса заказа (контракт
  /internal из соглашения internal-api, переиспользуем и для admin);
- 409 {code, reason} — недопустимый переход статуса заявки/пользователя
  (invalid_user_status / invalid_partner_status / already_approved /
  cannot_block_admin / not_a_courier).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_admin, get_db_session
from app.modules.admin.schemas import (
    AdminOrderListItem,
    AdminOrderListResponse,
    ApproveCourierRequest,
    ApprovePartnerRequest,
    BlockPartnerRequest,
    BlockUserRequest,
    BlockUserResponse,
    CourierModerationResponse,
    DashboardResponse,
    OrderHistoryItem,
    OrderHistoryResponse,
    PartnerModerationResponse,
    PendingCourierResponse,
    PendingCouriersListResponse,
    PendingPartnerResponse,
    PendingPartnersListResponse,
    ProblematicOrderResponse,
    ProblematicOrdersListResponse,
    RejectCourierRequest,
    RejectPartnerRequest,
    ReassignRequest,
    ReassignResponse,
    UnblockUserRequest,
    UnblockUserResponse,
)
from common import config
from app.modules.admin.service import (
    AdminConflictError,
    AdminNotFoundError,
    AdminService,
)
from app.modules.couriers.positions import TrackingPositions, get_positions
from app.modules.orders.pricing import calculate_price
from app.modules.orders.repository import as_utc
from app.modules.orders.service import (
    CourierNotFoundError,
    OrderNotFoundError,
    StatusConflictError,
)
from app.modules.orders.repository import as_utc
from common.enums import OrderStatus
from common.event_models import Address

router = APIRouter(prefix="/v1/admin", tags=["admin"])


def _get_service(db: AsyncSession = Depends(get_db_session)) -> AdminService:
    return AdminService(db)


def _conflict(e: AdminConflictError) -> JSONResponse:
    """409 {code, reason} — недопустимое действие над заявкой/пользователем."""
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"code": e.code, "reason": e.reason},
    )


def _order_conflict(e: StatusConflictError) -> JSONResponse:
    """409 {code, current_status, reason} — контракт из соглашения internal-api."""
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


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


# =====================================================================
# Заявки курьеров (задача 12)
# =====================================================================

@router.get(
    "/couriers/pending",
    response_model=PendingCouriersListResponse,
    summary="Заявки курьеров на модерации",
    description="""
Пользователи с ролью `courier`, зарегистрированные со статусом `pending`
(«Ожидает подтверждения», план М1): регистрация сразу создаёт профиль в
`core.couriers`, но до одобрения курьер не попадает на курьерские роуты
(403), не виден в автоназначении и не может выйти на смену.

Легаси-заявки — созданные до этой правки (`active` без профиля) — тоже
показываются, чтобы не потеряться при деплое; их approve создаёт профиль.

`user_id` в ответе — идентификатор заявки: approve/reject принимают его.
Отклонённые (`rejected`), заблокированные и уже одобренные в списке не
показываются. Только роль `admin`.
""",
)
async def list_pending_couriers(
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> PendingCouriersListResponse:
    items = [
        PendingCourierResponse(
            user_id=u.id,
            name=u.name,
            phone=u.phone,
            email=u.email,
            status=u.status,
            created_at=u.created_at,
        )
        for u in await service.list_pending_couriers()
    ]
    return PendingCouriersListResponse(items=items, total=len(items))


@router.post(
    "/couriers/{user_id}/approve",
    response_model=CourierModerationResponse,
    summary="Одобрить заявку курьера",
    description="""
Одобряет заявку: `users.status` → `active`. Профиль `core.couriers`
уже создан регистрацией («Не на смене», лимит 10) — после одобрения
курьер может войти, открыть смену и попадает в автоназначение.
Перелогиниваться не нужно: права проверяются по БД.

Легаси-заявка (`active` без профиля, создана до правки регистрации):
approve создаёт профиль (прежняя семантика).

409 `already_approved` — уже одобрен; 409 `invalid_user_status` —
заявка отклонена или пользователь заблокирован; 409 `not_a_courier` —
не курьер.
""",
    responses={404: {"description": "Пользователь не найден"}},
)
async def approve_courier(
    user_id: int,
    req: ApproveCourierRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> CourierModerationResponse:
    admin_id, _ = admin
    try:
        return await service.approve_courier(
            user_id, note=req.note, admin_id=admin_id
        )
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)


@router.post(
    "/couriers/{user_id}/reject",
    response_model=CourierModerationResponse,
    summary="Отклонить заявку курьера",
    description="""
Ставит пользователю статус `rejected` и удаляет созданный регистрацией
профиль: заявка исчезает из списка, повторный approve по ней невозможен
(409 `invalid_user_status`). Причина обязательна — пишется в служебный
лог. Одобренного курьера отклонить нельзя (409 `already_approved`) —
его можно только заблокировать (`/users/{id}/block`).
""",
    responses={404: {"description": "Пользователь не найден"}},
)
async def reject_courier(
    user_id: int,
    req: RejectCourierRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> CourierModerationResponse:
    admin_id, _ = admin
    try:
        return await service.reject_courier(
            user_id, reason=req.reason, admin_id=admin_id
        )
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)


# =====================================================================
# Заявки партнёров (задача 12) + блокировка
# =====================================================================

@router.get(
    "/partners/pending",
    response_model=PendingPartnersListResponse,
    summary="Заявки партнёров на модерации",
    description=(
        "Партнёры со статусом `pending`. Approve переводит в `active` — "
        "модерация меняет только статус; выдача/переключение ключей — модуль "
        "partners (M4, задачи 14–15)."
    ),
)
async def list_pending_partners(
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> PendingPartnersListResponse:
    items = [
        PendingPartnerResponse(
            partner_id=p.id,
            name=p.name,
            status=p.status,
            created_at=p.created_at,
        )
        for p in await service.list_pending_partners()
    ]
    return PendingPartnersListResponse(items=items, total=len(items))


@router.post(
    "/partners/{partner_id}/approve",
    response_model=PartnerModerationResponse,
    summary="Одобрить заявку партнёра",
    description="pending → active. 409 `invalid_partner_status` — не в pending.",
    responses={404: {"description": "Партнёр не найден"}},
)
async def approve_partner(
    partner_id: int,
    req: ApprovePartnerRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> PartnerModerationResponse:
    try:
        return await service.approve_partner(partner_id, note=req.note)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)


@router.post(
    "/partners/{partner_id}/reject",
    response_model=PartnerModerationResponse,
    summary="Отклонить заявку партнёра",
    description="pending → rejected. Причина обязательна (пишется в лог).",
    responses={404: {"description": "Партнёр не найден"}},
)
async def reject_partner(
    partner_id: int,
    req: RejectPartnerRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> PartnerModerationResponse:
    try:
        return await service.reject_partner(partner_id, reason=req.reason)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)


@router.post(
    "/partners/{partner_id}/block",
    response_model=PartnerModerationResponse,
    summary="Заблокировать партнёра",
    description=(
        "active → blocked. Причина обязательна. Проверка X-API-Key "
        "заблокированного партнёра (403) появится в модуле partners (M4); "
        "модерация меняет только статус."
    ),
    responses={404: {"description": "Партнёр не найден"}},
)
async def block_partner(
    partner_id: int,
    req: BlockPartnerRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> PartnerModerationResponse:
    try:
        return await service.block_partner(partner_id, reason=req.reason)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)


@router.post(
    "/partners/{partner_id}/unblock",
    response_model=PartnerModerationResponse,
    summary="Разблокировать партнёра",
    description="blocked → active.",
    responses={404: {"description": "Партнёр не найден"}},
)
async def unblock_partner(
    partner_id: int,
    req: ApprovePartnerRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> PartnerModerationResponse:
    try:
        return await service.unblock_partner(partner_id, note=req.note)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)


# =====================================================================
# Блокировка/разблокировка пользователей (задача 12)
# =====================================================================

@router.post(
    "/users/{user_id}/block",
    response_model=BlockUserResponse,
    summary="Заблокировать пользователя",
    description="""
Ставит `users.status = 'blocked'` (причина обязательна). Блокировка и
снятие заказов — одной транзакцией:

- курьеру с профилем его заказы в «Назначен» возвращаются в «Создан»
  (`order.released`, initiator=admin) — notify шлёт клиентам «заказ снят с
  курьера»; `released_orders` в ответе — id снятых заказов;
- «Забран»/«В пути» остаются за курьером (посылка у него на руках);
- автоназначение заблокированного не видит (фильтр «Активна» в
  /internal/couriers/available);
- админа заблокировать нельзя (409 `cannot_block_admin`);
- повторная блокировка идемпотентна: 200, `released_orders` пуст.

Вход по старому токену останется рабочим до конца его TTL (см. CHANGES:
блокировка не отзывает выданные токены — это зона identity).
""",
    responses={
        404: {"description": "Пользователь не найден"},
        409: {
            "description": "Админ либо пользователь не в статусе 'active'",
            "content": {"application/json": {
                "example": {"code": "cannot_block_admin",
                            "reason": "Admin users cannot be blocked"}}},
        },
    },
)
async def block_user(
    user_id: int,
    req: BlockUserRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> BlockUserResponse:
    admin_id, _ = admin
    try:
        user, released = await service.block_user(user_id, req.reason, admin_id=admin_id)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)
    return BlockUserResponse(
        user_id=user.id, status=user.status, released_orders=released
    )


@router.post(
    "/users/{user_id}/unblock",
    response_model=UnblockUserResponse,
    summary="Разблокировать пользователя",
    description=(
        "blocked → active. Только из 'blocked': отклонённая заявка курьера "
        "('rejected') разблокировкой не реанимируется (409 `invalid_user_status`) — "
        "модерация идёт через заявки."
    ),
    responses={404: {"description": "Пользователь не найден"}},
)
async def unblock_user(
    user_id: int,
    req: UnblockUserRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> UnblockUserResponse:
    admin_id, _ = admin
    try:
        user = await service.unblock_user(user_id, note=req.note, admin_id=admin_id)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    except AdminConflictError as e:
        return _conflict(e)
    return UnblockUserResponse(user_id=user.id, status=user.status)


# =====================================================================
# Ручное переназначение заказа (задача 12)
# =====================================================================

@router.post(
    "/orders/{order_id}/reassign",
    response_model=ReassignResponse,
    summary="Переназначить курьера вручную",
    description="""
Ручное переназначение администратором — ОДНОЙ транзакцией:

- `created` → назначение новому курью;
- `assigned` → снятие старого (`order.released`, initiator=admin) +
  назначение новому (`order.assigned`, initiator=admin);
- после операции заказ получает `auto_assign_disabled=true` (ФТ-44):
  очередь автоназначения его больше не трогает — курьер выбран админом.

Курьер валидируется как в `/internal/orders/{id}/assign`: 404, если
профиля нет; 409 `courier_off_shift` / `courier_limit_reached`; 409
`same_courier` — «переназначить в себя»; 409 `order_not_reassignable` —
статус не `created`/`assigned` («Забран» и дальше снять нельзя).
Причина обязательна: она уходит в журнал и событие `order.released`.
""",
    responses={
        401: {"description": "Токен не передан или недействителен"},
        403: {"description": "Роль не admin"},
        404: {
            "description": "Заказ или курьер не найден",
            "content": {"application/json": {
                "example": {"detail": "Order not found"}}},
        },
        409: {
            "description": "Конфликт статуса заказа или курьера",
            "content": {"application/json": {
                "example": {
                    "code": "courier_off_shift",
                    "current_status": "assigned",
                    "reason": "Courier is off shift",
                }}},
        },
    },
)
async def reassign_order(
    order_id: int,
    req: ReassignRequest,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> ReassignResponse:
    admin_id, _ = admin
    try:
        order, previous_courier_id = await service.reassign_order(
            order_id, req.new_courier_id, reason=req.reason, admin_id=admin_id
        )
    except OrderNotFoundError:
        raise _not_found("Order not found")
    except CourierNotFoundError:
        raise _not_found("Courier not found")
    except StatusConflictError as e:
        return _order_conflict(e)
    return ReassignResponse(
        order_id=order.id,
        status=order.status,
        courier_id=order.courier_id,
        previous_courier_id=previous_courier_id,
        auto_assign_disabled=order.auto_assign_disabled,
    )


# =====================================================================
# Проблемные заказы, поиск, история (задача 13)
# =====================================================================

@router.get(
    "/orders/problematic",
    response_model=ProblematicOrdersListResponse,
    summary="Проблемные заказы",
    description="""
Заказы, требующие внимания диспетчера (не тестовые, НЭ8), с кодами причин
(у одного заказа может быть несколько):

- `no_courier` — «Создан» дольше PROBLEM_CREATED_MINUTES (15 по умолчанию,
  env) без курьера;
- `expected_at_overdue` — просрочено ожидаемое время доставки;
- `no_courier_geo` — у назначенного курьера нет свежего положения в
  tracking (TTL 60–120 с — фактически «> 10 минут не выходил в эфир»);
  недоступность tracking — не 500: заказы в работе помечаются, диспетчер
  видит и решает (как degraded у /internal/couriers/available).
""",
)
async def list_problematic_orders(
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
    positions: TrackingPositions = Depends(get_positions),
) -> ProblematicOrdersListResponse:
    entries = await service.problematic_orders(positions)
    now = datetime.now(timezone.utc)
    items = [
        ProblematicOrderResponse(
            id=order.id,
            status=order.status,
            courier_id=order.courier_id,
            recipient_name=order.recipient.get("name", ""),
            dropoff_text=order.dropoff.get("text", ""),
            created_at=order.created_at,
            expected_at=order.expected_at,
            age_minutes=int(
                (now - as_utc(order.created_at)).total_seconds() // 60
            ),
            reasons=reasons,
        )
        for order, reasons in entries
    ]
    return ProblematicOrdersListResponse(
        items=items, total=len(items), generated_at=now
    )


@router.get(
    "/orders",
    response_model=AdminOrderListResponse,
    summary="Поиск заказов (номер/телефон/адрес)",
    description="""
Поиск для админ-таблицы (задача 13): `q` ищет по номеру заказа (точное
число), телефону получателя, телефону клиента и адресам забора/доставки
(подстрока, без учёта регистра). Без `q` — список всех заказов; `status`
уточняет фильтр; пагинация как у `GET /v1/orders`.

Тестовые заказы включаются намеренно: поиск — операционный инструмент,
администратор должен находить любые заказы (в отчётах тестовых нет — НЭ8).
""",
)
async def search_orders(
    admin: tuple[int, str] = Depends(get_current_admin),
    q: str | None = Query(None, min_length=1, max_length=100, examples=["7911"]),
    status_filter: OrderStatus | None = Query(
        None, alias="status", examples=["in_transit"]
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    service: AdminService = Depends(_get_service),
) -> AdminOrderListResponse:
    orders, total = await service.search_orders(
        q,
        status=status_filter,
        page=page,
        page_size=page_size,
    )
    items = [_admin_item(o) for o in orders]
    return AdminOrderListResponse(
        items=items, total=total, page=page, page_size=page_size
    )


@router.get(
    "/orders/{order_id}/history",
    response_model=OrderHistoryResponse,
    summary="История статусов заказа",
    description=(
        "Журнал переходов статуса для карточки заказа в admin-web "
        "(AntD Timeline): статус, время, инициатор, причина. "
        "404, если заказа нет."
    ),
    responses={404: {"description": "Заказ не найден"}},
)
async def order_history(
    order_id: int,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> OrderHistoryResponse:
    try:
        _, history = await service.order_history(order_id)
    except AdminNotFoundError as e:
        raise _not_found(str(e))
    items = [
        OrderHistoryItem(
            id=h.id,
            from_status=h.from_status,
            to_status=h.to_status,
            initiator=h.initiator,
            initiator_id=h.initiator_id,
            reason=h.reason,
            created_at=h.created_at,
        )
        for h in history
    ]
    return OrderHistoryResponse(order_id=order_id, items=items, total=len(items))


# =====================================================================
# Маршруты заказов (админка)
# =====================================================================

@router.get(
    "/orders/{order_id}/route",
    summary="Получить маршрут заказа",
    description="""
    Проксирует GET /internal/routing/{courier_id} из dispatch для получения
    реального маршрута курьера (GeoJSON LineString, остановки, degraded).
    Возвращает 404, если заказа нет или у него нет курьера.
    """,
    responses={404: {"description": "Заказ не найден или у заказа нет курьера"}},
)
async def get_order_route(
    order_id: int,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> dict:
    """Получить маршрут заказа через прокси в dispatch."""
    # Сначала проверяем, что заказ существует и у него есть курьер
    try:
        order = await service.get_order_by_id(order_id)
    except AdminNotFoundError:
        raise _not_found("Order not found")
    
    if not order.courier_id:
        raise _not_found("Order has no assigned courier")
    
    # Проксируем запрос в dispatch
    dispatch_url = f"{config.DISPATCH_URL}/internal/routing/{order.courier_id}"
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(dispatch_url)
            response.raise_for_status()
            data = response.json()
            # Добавляем order_id в ответ, если его нет
            if isinstance(data, dict) and "order_id" not in data:
                data["order_id"] = order_id
            return data
        except httpx.HTTPError as exc:
            log.warning(
                "Failed to fetch route from dispatch for order %s: %s",
                order_id,
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=503,
                detail="Failed to fetch route from dispatch service"
            )


@router.get(
    "/orders/{order_id}/track",
    summary="Получить историю трекинга заказа",
    description="""
    Проксирует историю точек из tracking за период. 
    Возвращает 404, если заказа нет.
    """,
    responses={404: {"description": "Заказ не найден"}},
)
async def get_order_track(
    order_id: int,
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
) -> dict:
    """Получить историю трекинга заказа через прокси в tracking."""
    try:
        order = await service.get_order_by_id(order_id)
    except AdminNotFoundError:
        raise _not_found("Order not found")
    
    # Проксируем запрос в tracking
    tracking_url = f"{config.TRACKING_URL}/internal/orders/{order_id}/track"
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(tracking_url)
            response.raise_for_status()
            data = response.json()
            # Добавляем order_id в ответ, если его нет
            if isinstance(data, dict) and "order_id" not in data:
                data["order_id"] = order_id
            return data
        except httpx.HTTPError as exc:
            log.warning(
                "Failed to fetch track from tracking for order %s: %s",
                order_id,
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=503,
                detail="Failed to fetch track from tracking service"
            )


# =====================================================================
# Дашборд (задача 13)
# =====================================================================

@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    summary="Сводка для дашборда",
    description="""
Числа для главной страницы админ-панели. Все метрики заказов — только по
не-тестовым (НЭ8), курьеры — только «Активные» (заблокированный не
считается свободным).

- `orders_active` — created+assigned+picked_up+in_transit;
- `orders_in_transit` / `orders_delivered` — по статусу;
- `couriers_free/busy/off` — по shift_status профилей;
- `pending_moderation` — заявки курьеров (без профиля) + заявки партнёров;
- `problematic_orders` — тот же расчёт, что у `/orders/problematic`;
- `avg_delivery_minutes` — среднее «создание → Доставлен» по всем
  доставленным (только «Доставлен», задача 13); `null`, если доставленных
  ещё нет.
""",
)
async def dashboard(
    admin: tuple[int, str] = Depends(get_current_admin),
    service: AdminService = Depends(_get_service),
    positions: TrackingPositions = Depends(get_positions),
) -> DashboardResponse:
    data = await service.dashboard(positions)
    return DashboardResponse(
        orders_active=data["orders_active"],
        orders_in_transit=data["orders_in_transit"],
        orders_delivered=data["orders_delivered"],
        couriers_free=data["couriers_free"],
        couriers_busy=data["couriers_busy"],
        couriers_off=data["couriers_off"],
        pending_moderation=data["pending_moderation"],
        problematic_orders=data["problematic_orders"],
        avg_delivery_minutes=data["avg_delivery_minutes"],
        updated_at=data["updated_at"],
    )


# =====================================================================
# Хелперы ответов
# =====================================================================

def _admin_item(order) -> AdminOrderListItem:
    """ORM → строка админ-таблицы (цена вычисляется на лету, как в /v1/orders)."""
    calc = calculate_price(
        Address.model_validate(order.pickup),
        Address.model_validate(order.dropoff),
        order.parcel.get("size", "M"),
    )
    return AdminOrderListItem(
        id=order.id,
        status=order.status,
        courier_id=order.courier_id,
        recipient_name=order.recipient.get("name", ""),
        recipient_phone=order.recipient.get("phone", ""),
        dropoff_text=order.dropoff.get("text", ""),
        is_test=order.is_test,
        price_rub=calc.price_rub,
        created_at=order.created_at,
    )


# Логгер для модуля
log = logging.getLogger(__name__)
