"""
Слой API модуля orders: HTTP-маршруты.
Заглушки для OpenAPI v0 — бизнес-логики нет, эндпойнты возвращают примеры.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, status

from common.enums import OrderStatus
from common.event_models import Address
from app.modules.orders.schemas import (
    CancelOrderRequest,
    CreateOrderRequest,
    OrderListResponse,
    OrderResponse,
    OrderShortResponse,
    OrderTrackResponse,
    Parcel,
    Recipient,
)

router = APIRouter(prefix="/v1/orders", tags=["orders"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _example_order(order_id: int = 1050) -> OrderResponse:
    """Заглушка: пример ответа для OpenAPI v0."""
    return OrderResponse(
        id=order_id,
        status=OrderStatus.CREATED,
        client_id=1,
        partner_id=None,
        external_id=None,
        courier_id=None,
        pickup=Address(text="Лиговский пр., д. 50", lat=59.9200, lon=30.3600),
        dropoff=Address(text="Невский пр., д. 28", lat=59.9355, lon=30.3257, extra="подъезд 3, этаж 4"),
        parcel=Parcel(weight_kg=2.5, length_cm=30, width_cm=20, height_cm=15, fragile=False),
        recipient=Recipient(name="Иван Иванов", phone="+79111234567"),
        comment=None,
        is_test=False,
        auto_assign_disabled=False,
        expected_at=None,
        created_at=_now(),
        updated_at=_now(),
    )


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать заказ (клиент)",
    description="Создаёт новый заказ от лица авторизованного клиента. "
                "Заглушка — возвращает пример ответа, в БД ничего не пишет.",
)
def create_order(req: CreateOrderRequest) -> OrderResponse:
    return _example_order()


@router.get(
    "",
    response_model=OrderListResponse,
    summary="Список заказов клиента",
    description="Возвращает пагинированный список заказов текущего клиента.",
)
def list_orders(
    page: int = Query(1, ge=1, examples=[1]),
    page_size: int = Query(20, ge=1, le=100, examples=[20]),
    status_filter: OrderStatus | None = Query(None, alias="status", examples=["in_transit"]),
) -> OrderListResponse:
    return OrderListResponse(items=[], total=0, page=page, page_size=page_size)


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Карточка заказа",
    description="Возвращает полную карточку заказа по id.",
)
def get_order(order_id: int) -> OrderResponse:
    if order_id != 1050:
        raise HTTPException(status_code=404, detail="Order not found")
    return _example_order(order_id)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Отменить заказ",
    description="Отмена заказа клиентом/партнёром/админом по правилам статус-машины.",
)
def cancel_order(order_id: int, req: CancelOrderRequest) -> OrderResponse:
    order = _example_order(order_id)
    order.status = OrderStatus.CANCELLED
    return order


@router.get(
    "/{order_id}/track",
    response_model=OrderTrackResponse,
    summary="Отследить заказ",
    description="Текущая геопозиция курьера и ETA для заказа в доставке.",
)
def track_order(order_id: int) -> OrderTrackResponse:
    return OrderTrackResponse(
        order_id=order_id,
        status=OrderStatus.IN_TRANSIT,
        courier_lat=59.9300,
        courier_lon=30.3400,
        eta_minutes=25,
    )
