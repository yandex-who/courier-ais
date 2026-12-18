"""Слой API внутренней ручки /internal/couriers/available (соглашение internal-api v0).

Вызывает dispatch (backend/dispatch/app/modules/assignment/gateways.py,
available_couriers) на каждом обходе очереди назначений и каждые 30 секунд
(sweeper). Ручка внутренняя: без авторизации (закрытая docker-сеть),
целиком скрыта из OpenAPI (`include_in_schema=False`) — в core.json её нет,
Nginx на /internal/* снаружи отвечает 404.

Контракт (dispatch):
    GET /internal/couriers/available
    200 OK
    [
        {
            "courier_id": 7,
            "shift_status": "free",
            "active_orders": 1,
            "max_active_orders": 3
        }
    ]

Требования: courier_id — core.couriers.id; только курьеры на смене
(shift_status != "off") со свободным лимитом (active_orders <
max_active_orders); active_orders — число заказов курьера в статусах
assigned / picked_up / in_transit. Пустой список — штатно: dispatch
получает NO_COURIER и оставляет заказ в очереди.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_db_session
from app.modules.couriers.schemas import AvailableCourierResponse
from app.modules.couriers.service import CourierService

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


@router.get(
    "/couriers/available",
    response_model=list[AvailableCourierResponse],
    summary="Курьеры, доступные для автоназначения (dispatch)",
)
async def couriers_available(
    db: AsyncSession = Depends(get_db_session),
) -> list[AvailableCourierResponse]:
    """Кандидаты автоназначения: на смене и не превысившие лимит активных заказов.

    Вызывается без JWT: consumers dispatch ходят внутри docker-сети.
    Курьеры, которые выходят на смену через POST /v1/couriers/shift/start,
    появляются здесь автоматически; ушедшие со смены (off) и работающие
    на пределе лимита — исключаются.
    """
    service = CourierService(db)
    return await service.available_couriers()
