"""Слой API внутренних ручек /internal/* модуля orders (соглашение internal-api v0).

Ходят только внутри docker-сети (dispatch, tracking, admin-web-бэкенд).
Авторизации нет: защита — закрытая сеть; из OpenAPI роутер скрыт целиком
(`include_in_schema=False`), в core.json его нет, Nginx на /internal/* отвечает 404.

Контракты заморожены вместе с common/events.py и модулями-потребителями:

| Ручка | Кто вызывает |
|---|---|
| POST /internal/orders/{id}/assign | dispatch (M7) |
| GET  /internal/orders/pending | dispatch (очередь, ФТ-25) |
| GET  /internal/orders/{id}/participant | tracking (M10, WebSocket) |
| GET  /internal/couriers/{courier_id}/orders/active | dispatch (M8, маршрут) |

Заглушек здесь нет: все ручки работают с БД и пишут события.
/users/{id}/contacts (identity) и /couriers/available (модуль couriers) —
не orders-домен, живут в своих модулях.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import Initiator
from common.event_models import OrderSnapshot
from app.dependencies import get_db_session
from app.modules.orders.schemas import (
    AssignOrderRequest,
    AssignOrderResponse,
    ParticipantResponse,
)
from app.modules.orders.service import (
    CourierNotFoundError,
    OrderNotFoundError,
    OrderService,
    StatusConflictError,
)

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


def _conflict(e: StatusConflictError) -> JSONResponse:
    """409 с телом контракта {code, current_status, reason} (НЭ7)."""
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


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Order not found"
    )


def _courier_not_found() -> HTTPException:
    """404 для несуществующего курьера (FK violation был бы 500 и ретраи)."""
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Courier not found"
    )


@router.post(
    "/orders/{order_id}/assign",
    response_model=AssignOrderResponse,
    summary="Назначить курьера (dispatch)",
)
async def assign_order(
    order_id: int,
    req: AssignOrderRequest,
    db: AsyncSession = Depends(get_db_session),
) -> AssignOrderResponse:
    """created → assigned: блокировка строки и профиля курьера, валидации
    (курьер существует/на смене/лимит не полон, для system — не is_test и
    не auto_assign_disabled), 200/409/404, событие order.assigned.

    Тело: {"courier_id": 7, "initiator": "system"|"admin"}. initiator=system —
    автоназначение dispatch, admin — ручное переназначение (модуль admin, блок 4);
    остальных инициаторов internal-вызовы не шлют — режем 422 на схеме.

    Коды ответа — как их трактует dispatch (gateways.AssignResult):
    200 OK | 409 CONFLICT (не ретраится) | 404 NOT_FOUND | прочие 4xx REJECTED.
    """
    if req.initiator not in (Initiator.SYSTEM, Initiator.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="initiator must be 'system' or 'admin'",
        )
    service = OrderService(db)
    try:
        order = await service.assign_order(order_id, req.courier_id, req.initiator)
    except OrderNotFoundError:
        raise _not_found()
    except CourierNotFoundError:
        # Курьера нет — 404 с понятным detail (не 500 от FK violation).
        raise _courier_not_found()
    except StatusConflictError as e:
        return _conflict(e)  # type: ignore[return-value]
    return AssignOrderResponse(order_id=order.id, status=order.status)


@router.get(
    "/orders/pending",
    response_model=list[OrderSnapshot],
    summary="Очередь заказов, ждущих курьера (dispatch)",
)
async def pending_orders(
    limit: int = Query(50, ge=1, le=200, examples=[50]),
    db: AsyncSession = Depends(get_db_session),
) -> list[OrderSnapshot]:
    """Снимки OrderSnapshot: статус created, is_test=false, автоназначение
    включено, старые первыми (повторный обход по возрасту, ФТ-25)."""
    service = OrderService(db)
    return await service.pending_orders(limit=limit)


@router.get(
    "/orders/{order_id}/participant",
    response_model=ParticipantResponse,
    summary="Проверка участника заказа (tracking, WebSocket)",
    responses={
        404: {
            "description": "Заказа нет",
            "content": {"application/json": {
                "example": {"detail": "Order not found"}}},
        },
        422: {
            "description": "role не из client/courier/admin",
            "content": {"application/json": {
                "example": {"detail": "Input should be 'client', 'courier' or 'admin'"}}},
        },
    },
)
async def order_participant(
    order_id: int,
    user_id: int = Query(..., gt=0, examples=[5]),
    role: Literal["client", "courier", "admin"] = Query(..., examples=["courier"]),
    db: AsyncSession = Depends(get_db_session),
) -> ParticipantResponse:
    """Участник ли user_id (users.id из claim sub) для заказа.

    role=courier: ядро резолвит couriers.id по couriers.user_id и сравнивает
    с orders.courier_id (соглашение: прямой сравнение order.courier_id ==
    user_id верно только при случайном совпадении id). «Не участник» —
    штатный 200 is_participant=false, не 403/404.
    """
    service = OrderService(db)
    try:
        return await service.participant(order_id, user_id, role)
    except OrderNotFoundError:
        raise _not_found()


@router.get(
    "/couriers/{courier_id}/orders/active",
    response_model=list[OrderSnapshot],
    summary="Активные заказы курьера (dispatch, маршрут)",
)
async def courier_active_orders(
    courier_id: int,
    db: AsyncSession = Depends(get_db_session),
) -> list[OrderSnapshot]:
    """Снимки OrderSnapshot заказов курьера в assigned/picked_up/in_transit —
    вход для построения маршрута (M8): забор раньше доставки своего заказа."""
    service = OrderService(db)
    return await service.active_orders_by_courier(courier_id)
