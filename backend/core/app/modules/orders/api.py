"""Слой API модуля orders: HTTP-маршруты.

Реальный эндпойнт: GET /v1/orders/{order_id} — карточка заказа с проверкой
доступа «участников» (клиент-создатель, назначенный курьер, админ).
Правила доступа и коды 401/403/404 — см. app/modules/orders/service.py.

Остальные маршруты — заглушки OpenAPI v0 (в БД ничего не пишут),
помечены «(заглушка)» в description.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus
from common.event_models import Address
from app.dependencies import get_db_session, get_token_data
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
from app.modules.orders.service import (
    AccessDeniedError,
    OrderNotFoundError,
    OrderService,
)

router = APIRouter(prefix="/v1/orders", tags=["orders"])


async def get_current_user(token_data=Depends(get_token_data)) -> tuple[int, str]:
    """(user_id, role) из проверенного Bearer JWT (общая 401-логика —
    app/dependencies.py: auto_error=False, подпись, срок, тип, отзыв jti)."""
    role_value = (
        token_data.role.value if hasattr(token_data.role, "value") else token_data.role
    )
    return token_data.user_id, role_value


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
                "**(заглушка)** — возвращает пример ответа, в БД ничего не пишет.",
)
def create_order(req: CreateOrderRequest) -> OrderResponse:
    return _example_order()


@router.get(
    "",
    response_model=OrderListResponse,
    summary="Список заказов клиента",
    description="Возвращает пагинированный список заказов текущего клиента. **(заглушка)**",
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
    summary="Карточка заказа (участники: клиент, назначенный курьер, админ)",
    description="""
Возвращает полную карточку заказа по id. Требуется Bearer JWT.

**Правила доступа (участники заказа):**
- `client` — заказ, который он создал (`orders.client_id` = его `users.id`);
- `courier` — заказ, назначенный его профилю (`orders.courier_id` → `core.couriers.id`
  по `users.id` из JWT), в любом статусе: курьеру нужна карточка и до забора,
  и в пути, и после доставки;
- `admin` — любой заказ (staff).

Партнёры читают свои заказы через api-key (модуль partners), сюда не входят.

**Коды HTTP:**
- `401 Unauthorized` — токен не передан, невалиден или истёк;
- `403 Forbidden` — у курьера из токена нет профиля в `core.couriers` (неучтённый курьер);
- `404 Not Found` — заказ не существует **или** не является вашим
  (существование чужих заказов не раскрываем).
""",
    responses={
        401: {
            "description": "Токен не передан, невалиден или истёк",
            "content": {"application/json": {
                "example": {"detail": "Invalid or expired token"}}},
        },
        403: {
            "description": "Курьер без профиля в core.couriers (неучтённый курьер)",
            "content": {"application/json": {
                "example": {"detail": "Courier profile not found"}}},
        },
        404: {
            "description": "Заказ не существует или вызывающий не его участник",
            "content": {"application/json": {
                "example": {"detail": "Order not found"}}},
        },
    },
)
async def get_order(
    order_id: int,
    user: tuple[int, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> OrderResponse:
    """Карточка заказа с проверкой доступа участников."""
    user_id, role = user
    service = OrderService(db)
    try:
        order = await service.get_for_user(order_id, user_id, role)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except OrderNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Order not found"
        )
    return OrderResponse.model_validate(order)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Отменить заказ",
    description="Отмена заказа клиентом/партнёром/админом по правилам статус-машины. **(заглушка)**",
)
def cancel_order(order_id: int, req: CancelOrderRequest) -> OrderResponse:
    order = _example_order(order_id)
    order.status = OrderStatus.CANCELLED
    return order


@router.get(
    "/{order_id}/track",
    response_model=OrderTrackResponse,
    summary="Отследить заказ",
    description="Текущая геопозиция курьера и ETA для заказа в доставке. **(заглушка)**",
)
def track_order(order_id: int) -> OrderTrackResponse:
    return OrderTrackResponse(
        order_id=order_id,
        status=OrderStatus.IN_TRANSIT,
        courier_lat=59.9300,
        courier_lon=30.3400,
        eta_minutes=25,
    )
