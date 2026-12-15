"""Слой API модуля couriers: курьеры и смены.

Реальные эндпойнты: GET /v1/couriers/orders (активные заказы курьера) и
GET /v1/couriers/orders/{order_id} (карточка назначенного заказа) — читают БД,
видимость ограничена назначенными курьеру заказами (см. couriers/service.py).
Остальные маршруты — заглушки OpenAPI v0, помечены «(заглушка)» в description.

Ревью: STUB_COURIER_ID удалён. Идентификация курьера двухступенчатая:
claim courier_id из JWT (id профиля core.couriers; identity кладёт его при
выпуске токена) + DB-fallback по couriers.user_id для старых токенов.
401-логика общая с identity: app/dependencies.py (auto_error=False + ручной 401).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus, Role, ShiftStatus
from app.db.models import Order
from app.dependencies import get_db_session, get_token_data, revocation_store
from app.modules.couriers.schemas import (
    CourierOrderResponse,
    CourierOrdersListResponse,
    EndShiftResponse,
    RefuseOrderRequest,
    StartShiftResponse,
    UpdateLocationRequest,
    UpdateOrderStatusRequest,
)
from app.modules.couriers.service import CourierService
from app.modules.orders.service import AccessDeniedError, OrderNotFoundError

router = APIRouter(prefix="/v1/couriers", tags=["couriers"])


async def get_current_courier(
    token_data=Depends(get_token_data),
    db: AsyncSession = Depends(get_db_session),
) -> tuple[int, int | None]:
    """
    (user_id, courier_id) из проверенного токена курьера.

    courier_id — id профиля в core.couriers: из claim-а токена (ревью:
    STUB_COURIER_ID → TokenData.courier_id), при отсутствии claim-а —
    из БД по couriers.user_id (DB-fallback). None — профиля нет.

    Raises:
        HTTPException 403: Роль токена не COURIER
    """
    role_value = (
        token_data.role.value if hasattr(token_data.role, "value") else token_data.role
    )
    if role_value != Role.COURIER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Courier role required",
        )

    courier_id = token_data.courier_id
    if courier_id is None:
        # DB-fallback: токен без courier_id claim (старый формат).
        service = CourierService(db)
        courier_id = await service.get_profile_id_by_user_id(token_data.user_id)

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


# ============== Смены ==============

@router.post(
    "/shift/start",
    response_model=StartShiftResponse,
    summary="Открыть смену",
    description="Переводит курьера в статус FREE (на смене, свободен). **(заглушка)**",
)
def start_shift(
    courier=Depends(get_current_courier),
) -> StartShiftResponse:
    user_id, courier_id = courier
    return StartShiftResponse(
        courier_id=courier_id or user_id,
        shift_status=ShiftStatus.FREE,
        started_at=datetime.now(timezone.utc),
    )


@router.post(
    "/shift/end",
    response_model=EndShiftResponse,
    summary="Закрыть смену",
    description="Переводит курьера в статус OFF (вне смены). **(заглушка)**",
)
def end_shift(
    courier=Depends(get_current_courier),
) -> EndShiftResponse:
    user_id, courier_id = courier
    return EndShiftResponse(
        courier_id=courier_id or user_id,
        shift_status=ShiftStatus.OFF,
        ended_at=datetime.now(timezone.utc),
    )


# ============== Заказы курьера (реальная логика) ==============

@router.get(
    "/orders",
    response_model=CourierOrdersListResponse,
    summary="Назначенные заказы курьера",
    description="""
Активные заказы текущего курьера (assigned / picked_up / in_transit),
новые сверху. Требуется Bearer JWT с ролью COURIER.

**Коды HTTP:** `401` — токен не передан/невалиден, `403` — роль не COURIER
или у курьера нет профиля в `core.couriers`.
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: {
            "description": "Роль не COURIER или профиль курьера не найден",
            "content": {"application/json": {
                "example": {"detail": "Courier profile not found"}}},
        },
    },
)
async def list_courier_orders(
    courier=Depends(get_current_courier),
    db: AsyncSession = Depends(get_db_session),
) -> CourierOrdersListResponse:
    """Активные заказы, назначенные профилю текущего курьера."""
    _, courier_id = courier
    if courier_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Courier profile not found",
        )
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
- `403 Forbidden` — роль токена не COURIER, либо у курьера нет профиля в `core.couriers`
- `404 Not Found` — заказ не существует или не назначен курьеру
(существование чужих заказов не раскрываем)
""",
    responses={
        401: {
            "description": "Токен не передан или недействителен",
            "content": {"application/json": {
                "example": {"detail": "JWT token is required"}}},
        },
        403: {
            "description": "Роль не COURIER или профиль курьера не найден",
            "content": {"application/json": {
                "example": {"detail": "Courier profile not found"}}},
        },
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
    if courier_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Courier profile not found",
        )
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


# ============== Действия с заказами (заглушки) ==============

@router.post(
    "/orders/{order_id}/accept",
    response_model=CourierOrderResponse,
    summary="Принять заказ (курьером)",
    description="Назначенный заказ переводится в работу курьером. **(заглушка)**",
)
def accept_order(
    order_id: int,
    courier=Depends(get_current_courier),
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
    description="Курьер отказывается от назначенного заказа. **(заглушка)**",
)
def refuse_order(
    order_id: int,
    req: RefuseOrderRequest,
    courier=Depends(get_current_courier),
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
    description="Курьер переводит заказ по статус-машине (PICKED_UP / IN_TRANSIT / DELIVERED). **(заглушка)**",
)
def update_order_status(
    order_id: int,
    req: UpdateOrderStatusRequest,
    courier=Depends(get_current_courier),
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
    description="Курьер передаёт свою геопозицию. **(заглушка)** — запись геопозиции в сервисе tracking.",
)
def update_location(req: UpdateLocationRequest) -> None:
    # Заглушка: реальная запись геопозиции — в сервисе tracking.
    return None
