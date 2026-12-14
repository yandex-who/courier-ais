"""
Слой API модуля couriers: курьеры и смены.
Заглушки для OpenAPI v0.
"""
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from common.enums import OrderStatus, Role, ShiftStatus
from common.security import TokenError, decode_access_token
from app.modules.couriers.schemas import (
    CourierOrderResponse,
    CourierOrdersListResponse,
    EndShiftResponse,
    RefuseOrderRequest,
    StartShiftResponse,
    UpdateLocationRequest,
    UpdateOrderStatusRequest,
)

router = APIRouter(prefix="/v1/couriers", tags=["couriers"])

# ============== JWT Security ==============

security = HTTPBearer(
    scheme_name="bearerAuth",
    bearerFormat="JWT",
    description="JWT токен с ролью COURIER",
)


async def get_current_courier(
    authorization: HTTPAuthorizationCredentials = Depends(security),
) -> int:
    """
    Извлекает user_id из токена курьера.

    Требует JWT токен с ролью COURIER.

    Raises:
        HTTPException 401: Токен не передан или недействителен
        HTTPException 403: Роль токена не COURIER
    """
    token = authorization.credentials

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="JWT token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    jwt_secret = os.environ.get("JWT_SECRET", "jwt_secret")

    try:
        token_data = decode_access_token(token, jwt_secret)
    except TokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    role_value = (
        token_data.role.value
        if hasattr(token_data.role, "value")
        else token_data.role
    )
    if role_value != Role.COURIER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Courier role required",
        )

    return token_data.user_id


# ============== Stub data ==============

# Заглушка: заказ 1050 «назначен» курьеру 42.
STUB_COURIER_ID = 42
STUB_ORDER_ID = 1050
STUB_ORDER = dict(
    recipient_name="Иван Иванов",
    recipient_phone="+79111234567",
    pickup_text="Лиговский пр., д. 50",
    dropoff_text="Невский пр., д. 28",
    lat=59.94,
    lon=30.33,
)


# ============== CRUD Operations ==============

@router.post(
    "/shift/start",
    response_model=StartShiftResponse,
    summary="Открыть смену",
)
def start_shift(courier_id: int = Depends(get_current_courier)) -> StartShiftResponse:
    return StartShiftResponse(
        courier_id=courier_id,
        shift_status=ShiftStatus.FREE,
        started_at=datetime.now(timezone.utc),
    )


@router.post(
    "/shift/end",
    response_model=EndShiftResponse,
    summary="Закрыть смену",
)
def end_shift(courier_id: int = Depends(get_current_courier)) -> EndShiftResponse:
    return EndShiftResponse(
        courier_id=courier_id,
        shift_status=ShiftStatus.OFF,
        ended_at=datetime.now(timezone.utc),
    )


@router.get(
    "/orders",
    response_model=CourierOrdersListResponse,
    summary="Назначенные заказы курьера",
)
def list_courier_orders(
    courier_id: int = Depends(get_current_courier),
) -> CourierOrdersListResponse:
    example = CourierOrderResponse(
        id=STUB_ORDER_ID,
        status=OrderStatus.ASSIGNED,
        **STUB_ORDER,
    )
    return CourierOrdersListResponse(items=[example], total=1)


@router.get(
    "/orders/{order_id}",
    response_model=CourierOrderResponse,
    summary="Карточка заказа (только для назначенного курьера)",
    description="""
    Возвращает карточку заказа только если он назначен текущему курьеру.

    **Правила доступа:**
    - Курьер видит только заказы со статусом `ASSIGNED`, назначенные ему.
    - Чужие, несуществующие заказы и заказы в других статусах → `404`,
      чтобы не раскрывать существование чужих сущностей.

    **Коды HTTP:**
    - `401 Unauthorized` — JWT не передан или недействителен
    - `403 Forbidden` — роль токена ≠ COURIER
    - `404 Not Found` — заказ не существует / не назначен / не в том статусе

    **Требуется JWT токен** с ролью COURIER.
    """,
    responses={
        401: {
            "description": "JWT не передан или недействителен",
            "content": {
                "application/json": {
                    "examples": {
                        "missing": {
                            "summary": "Токен отсутствует",
                            "value": {"detail": "JWT token is required"},
                        },
                        "invalid": {
                            "summary": "Токен битый или протух",
                            "value": {"detail": "Invalid or expired token"},
                        },
                    }
                }
            },
        },
        403: {
            "description": "Роль токена не COURIER",
            "content": {
                "application/json": {
                    "example": {"detail": "Courier role required"}
                }
            },
        },
        404: {
            "description": "Заказ не существует или не назначен курьеру",
            "content": {
                "application/json": {
                    "example": {"detail": "Order not found or not assigned to you"}
                }
            },
        },
    },
)
def get_courier_order(
    order_id: int,
    courier_id: int = Depends(get_current_courier),
) -> CourierOrderResponse:
    # Заглушка: заказ 1050 назначен только курьеру 42.
    if order_id != STUB_ORDER_ID or courier_id != STUB_COURIER_ID:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found or not assigned to you",
        )

    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.ASSIGNED,
        **STUB_ORDER,
    )


@router.post(
    "/orders/{order_id}/accept",
    response_model=CourierOrderResponse,
    summary="Принять заказ (курьером)",
)
def accept_order(
    order_id: int,
    courier_id: int = Depends(get_current_courier),
) -> CourierOrderResponse:
    if order_id != STUB_ORDER_ID or courier_id != STUB_COURIER_ID:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found or not assigned to you",
        )
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.ASSIGNED,
        **STUB_ORDER,
    )


@router.post(
    "/orders/{order_id}/refuse",
    response_model=CourierOrderResponse,
    summary="Отказаться от заказа (до забора)",
)
def refuse_order(
    order_id: int,
    req: RefuseOrderRequest,
    courier_id: int = Depends(get_current_courier),
) -> CourierOrderResponse:
    if order_id != STUB_ORDER_ID or courier_id != STUB_COURIER_ID:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found or not assigned to you",
        )
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.CREATED,
        **STUB_ORDER,
    )


@router.post(
    "/orders/{order_id}/status",
    response_model=CourierOrderResponse,
    summary="Обновить статус заказа курьером",
)
def update_order_status(
    order_id: int,
    req: UpdateOrderStatusRequest,
    courier_id: int = Depends(get_current_courier),
) -> CourierOrderResponse:
    if order_id != STUB_ORDER_ID or courier_id != STUB_COURIER_ID:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found or not assigned to you",
        )
    return CourierOrderResponse(
        id=order_id,
        status=req.target_status,
        **STUB_ORDER,
    )


@router.post(
    "/location",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Передать геопозицию",
)
def update_location(req: UpdateLocationRequest) -> None:
    return None