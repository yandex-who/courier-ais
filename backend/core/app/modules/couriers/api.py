"""
Слой API модуля couriers: курьеры и смены.
Заглушки для OpenAPI v0.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status, Query

from common.enums import OrderStatus, ShiftStatus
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

def get_current_courier(token: str = Depends(str)) -> int:
    """
    Извлекает user_id из токена курьера.
    
    Требует JWT токен с ролью COURIER.
    
    Raises:
        HTTPException 401: Токен не передан или недействителен
        HTTPException 403: Роль токена не COURIER
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="JWT token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        from config import settings
        
        token_data = decode_access_token(token, settings.JWT_SECRET)
        
        if token_data.role != Role.COURIER:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Courier role required"
            )
        
        return token_data.user_id
        
    except TokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


Role = type("Role", (), {"COURIER": "courier"})  # stub for type checking


# ============== CRUD Operations ==============

@router.post(
    "/shift/start",
    response_model=StartShiftResponse,
    summary="Открыть смену",
    security=[{"bearerAuth": []}],
    description="""
    Курьер начинает рабочую смену.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """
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
    security=[{"bearerAuth": []}],
    description="""
    Курьер завершает рабочую смену.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """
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
    security=[{"bearerAuth": []}],
    description="""
    Возвращает список заказов, назначенных текущему курьеру.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """
)
def list_courier_orders(courier_id: int = Depends(get_current_courier)) -> CourierOrdersListResponse:
    # Заглушка: пока всегда возвращает 1 заказ (order_id=1050)
    example = CourierOrderResponse(
        id=1050,
        status=OrderStatus.ASSIGNED,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_text="Лиговский пр., д. 50",
        dropoff_text="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )
    return CourierOrdersListResponse(items=[example], total=1)


@router.get(
    "/orders/{order_id}",
    response_model=CourierOrderResponse,
    summary="Карточка заказа (только для назначенного курьера)",
    security=[{"bearerAuth": []}],
    description="""
    Возвращает карточку заказа только если она назначена текущему курьеру.
    
    **Правила доступа:**
    - Курьер может видеть только заказы, которые ему назначены (status=ASSIGNED)
    - Курьер не может видеть чужие заказы или заказы без курьера
    
    **Коды HTTP:**
    - `401 Unauthorized` — токен не передан или недействителен
    - `403 Forbidden` — токен имеет другую роль (не COURIER)
    - `404 Not Found` — заказ не существует или не назначен курьеру
    
    **Требуется JWT токен** с ролью COURIER.
    """,
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {
                "application/json": {
                    "example": {"detail": "JWT token is required"}
                }
            }
        },
        403: {
            "description": "Роль токена не COURIER",
            "content": {
                "application/json": {
                    "example": {"detail": "Courier role required"}
                }
            }
        },
        404: {
            "description": "Заказ не существует или не назначен курьеру",
            "content": {
                "application/json": {
                    "example": {"detail": "Order not found or not assigned to you"}
                }
            }
        }
    }
)
def get_courier_order(
    order_id: int,
    courier_id: int = Depends(get_current_courier)
) -> CourierOrderResponse:
    """
    Возвращает карточку заказа, назначенного курьеру.
    
    Возвращает 404 если:
    - Заказ не существует
    - Заказ не назначен этому курьеру
    - Заказ находится в другом статусе (например CREATED, CANCELLED)
    """
    # Заглушка: пока всегда возвращает 1 заказ (order_id=1050)
    if order_id != 1050:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found or not assigned to you"
        )
    
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.ASSIGNED,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_text="Лиговский пр., д. 50",
        dropoff_text="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/orders/{order_id}/accept",
    response_model=CourierOrderResponse,
    summary="Принять заказ (курьером)",
    security=[{"bearerAuth": []}],
    description="""
    Курьер подтверждает, что берёт заказ в работу.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """
)
def accept_order(
    order_id: int,
    courier_id: int = Depends(get_current_courier)
) -> CourierOrderResponse:
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.ASSIGNED,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_text="Лиговский пр., д. 50",
        dropoff_text="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/orders/{order_id}/refuse",
    response_model=CourierOrderResponse,
    summary="Отказаться от заказа (до забора)",
    security=[{"bearerAuth": []}],
    description="""
    Курьер отказывается от заказа — статус возвращается в CREATED.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """
)
def refuse_order(
    order_id: int,
    req: RefuseOrderRequest,
    courier_id: int = Depends(get_current_courier)
) -> CourierOrderResponse:
    return CourierOrderResponse(
        id=order_id,
        status=OrderStatus.CREATED,  # после отказа — обратно в Создан
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_text="Лиговский пр., д. 50",
        dropoff_text="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/orders/{order_id}/status",
    response_model=CourierOrderResponse,
    summary="Обновить статус заказа курьером",
    security=[{"bearerAuth": []}],
    description="""
    Курьер переводит заказ в PICKED_UP, IN_TRANSIT или DELIVERED.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """
)
def update_order_status(
    order_id: int,
    req: UpdateOrderStatusRequest,
    courier_id: int = Depends(get_current_courier)
) -> CourierOrderResponse:
    return CourierOrderResponse(
        id=order_id,
        status=req.target_status,
        recipient_name="Иван Иванов",
        recipient_phone="+79111234567",
        pickup_text="Лиговский пр., д. 50",
        dropoff_text="Невский пр., д. 28",
        lat=59.94,
        lon=30.33,
    )


@router.post(
    "/location",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Передать геопозицию",
    security=[{"bearerAuth": []}],
    description="""
    Курьер шлёт свои координаты. Заглушка — всегда 204.
    
    Курьер должен быть авторизован (JWT с ролью COURIER).
    """,
)
def update_location(req: UpdateLocationRequest) -> None:
    # Заглушка: реальная запись геопозиции — в сервисе tracking.
    return None
