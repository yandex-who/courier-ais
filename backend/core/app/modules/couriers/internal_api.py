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
            "max_active_orders": 10,
            "degraded": false
        }
    ]

Требования: courier_id — core.couriers.id; только курьеры-кандидаты
автоназначения (shift_status в free/busy — ending и off новых заказов
не получают: «заканчивающий смену» довозит активные, но в очередь
назначений не возвращается) со свободным лимитом (active_orders <
max_active_orders) и с пользователем в статусе «Активна»; active_orders —
число заказов курьера в статусах assigned / picked_up / in_transit.
degraded (задача 10): True — нет свежих координат из tracking (нет точки /
tracking недоступен); курьер остаётся в ответе, dispatch сам решает, кого
брать (SelectCourier требует свежую позицию). Пустой список — штатно:
dispatch получает NO_COURIER и оставляет заказ в очереди.

Свежесть координат — внешний по отношению к БД вопрос, поэтому клиент
tracking (positions.py) внедряется FastAPI-зависимостью: в тестах
подменяется dependency_overrides, в проде один httpx-клиент на процесс.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_db_session
from app.modules.couriers.positions import TrackingPositions, get_positions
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
    positions: TrackingPositions = Depends(get_positions),
) -> list[AvailableCourierResponse]:
    """Кандидаты автоназначения: free/busy, «Активна», не превысившие лимит.

    Вызывается без JWT: consumers dispatch ходят внутри docker-сети.
    Курьеры, которые выходят на смену через POST /v1/couriers/shift/start,
    появляются здесь автоматически; ушедшие со смены (off), заканчивающие
    (ending — репорт Макара: довозят активные заказы, новых не получают),
    работающие на пределе лимита и заблокированные админом — исключаются.

    Свежесть координата проверяется у tracking (positions.py): tracking
    недоступен → курьеры возвращаются с degraded=true (не 500) — dispatch
    фильтрует их сам, очередь назначений продолжает жить.
    """
    service = CourierService(db)
    return await service.available_couriers(positions=positions)
