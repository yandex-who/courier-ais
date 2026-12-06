"""
Слой API модуля admin: администрирование.
Заглушки для OpenAPI v0.
"""
from datetime import datetime, timezone

from fastapi import APIRouter

from app.modules.admin.schemas import (
    ApproveRequest,
    BlockUserRequest,
    DashboardResponse,
    PendingCourierResponse,
    PendingCouriersListResponse,
    ReassignRequest,
    RejectRequest,
)

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get(
    "/couriers/pending",
    response_model=PendingCouriersListResponse,
    summary="Заявки курьеров на модерации",
)
def list_pending_couriers() -> PendingCouriersListResponse:
    example = PendingCourierResponse(
        id=12,
        user_id=42,
        name="Пётр Петров",
        phone="+79111234567",
        email="peter@example.com",
        applied_at=datetime.now(timezone.utc),
    )
    return PendingCouriersListResponse(items=[example], total=1)


@router.post(
    "/couriers/{courier_id}/approve",
    summary="Одобрить заявку курьера",
    include_in_schema=False,
)
def approve_courier(courier_id: int, req: ApproveRequest) -> dict:
    return {"status": "ok", "courier_id": courier_id, "action": "approved"}


@router.post(
    "/couriers/{courier_id}/reject",
    summary="Отклонить заявку курьера",
    include_in_schema=False,
)
def reject_courier(courier_id: int, req: RejectRequest) -> dict:
    return {"status": "ok", "courier_id": courier_id, "action": "rejected"}


@router.post(
    "/orders/{order_id}/reassign",
    summary="Переназначить курьера вручную",
    include_in_schema=False,
)
def reassign_order(order_id: int, req: ReassignRequest) -> dict:
    return {
        "status": "ok",
        "order_id": order_id,
        "new_courier_id": req.new_courier_id,
    }


@router.post(
    "/users/{user_id}/block",
    summary="Заблокировать пользователя",
    include_in_schema=False,
)
def block_user(user_id: int, req: BlockUserRequest) -> dict:
    return {"status": "ok", "user_id": user_id, "action": "blocked"}


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    summary="Сводка для дашборда",
)
def dashboard() -> DashboardResponse:
    return DashboardResponse(
        orders_active=12,
        orders_in_transit=5,
        couriers_free=8,
        couriers_busy=4,
        couriers_off=20,
        pending_moderation=2,
        problematic_orders=1,
        updated_at=datetime.now(timezone.utc),
    )
