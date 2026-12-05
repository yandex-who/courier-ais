"""
Слой API модуля couriers: курьеры и смены.
Заглушки для OpenAPI v0.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status

from app.modules.couriers.schemas import (
    CourierOrderResponse,
    CourierOrdersListResponse,
    EndShiftResponse,
    RefuseOrderRequest,
    StartShiftResponse,
    UpdateLocationRequest,
    UpdateOrderStatusRequest,
)
from app.modules.orders.status_machine import OrderStatus

router = APIRouter(prefix="/v1/couriers", tags=["couriers"])


@router.post(
    "/shift/start",
    response_model=StartShiftResponse,
    summary="Открыть смену",
)
def start_shift() -> StartShiftResponse:
    return StartShiftResponse(
        courier_id=12,
        shift_status="free",
        started_at=datetime.now(timezone.utc),
    )


@router.post(
    "/shift/end",
    response_model=EndShiftResponse,
    summary="Закрыть смену",
)
def end_shift() -> EndShiftResponse:
    return EndShiftResponse(
        courier_id=12,
        shift_status="off",
        ended_at=datetime.now(timezone.utc),
    )


@router.get(
    "/orders",
    response_model=CourierOrdersListResponse,
    summary="Назначенные заказы курьера",
)
def list_courier_orders() -> CourierOrdersListResponse:
    example = CourierOrderResponse(
        id=1050,
        status=OrderStatus.ASSIGNED,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_address_short="Лиговский пр., д. 50",
        delivery_address_short="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )
    return CourierOrdersListResponse(items=[example], total=1)


@router.post(
    "/orders/{order_id}/accept",
    response_model=CourierOrderResponse,
    summary="Принять заказ (курьером)",
    description="Курьер подтверждает, что берёт заказ в работу.",
)
def accept_order(order_id: int) -> CourierOrderResponse:
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.ASSIGNED,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_address_short="Лиговский пр., д. 50",
        delivery_address_short="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/orders/{order_id}/refuse",
    response_model=CourierOrderResponse,
    summary="Отказаться от заказа (до забора)",
    description="Курьер отказывается от заказа — статус возвращается в CREATED.",
)
def refuse_order(order_id: int, req: RefuseOrderRequest) -> CourierOrderResponse:
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.CREATED,  # после отказа — обратно в Создан
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_address_short="Лиговский пр., д. 50",
        delivery_address_short="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/orders/{order_id}/status",
    response_model=CourierOrderResponse,
    summary="Обновить статус заказа курьером",
    description="Курьер переводит заказ в PICKED_UP, IN_TRANSIT или DELIVERED.",
)
def update_order_status(
    order_id: int,
    req: UpdateOrderStatusRequest,
) -> CourierOrderResponse:
    return CourierOrderResponse(
        id=order_id,
        status=req.target_status,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_address_short="Лиговский пр., д. 50",
        delivery_address_short="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/location",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Передать геопозицию",
    description="Курьер шлёт свои координаты. Заглушка — всегда 204.",
)
def update_location(req: UpdateLocationRequest) -> None:
    # Заглушка: реальная запись геопозиции — в сервисе tracking.
    return None
