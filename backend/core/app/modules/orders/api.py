"""Слой API модуля orders: HTTP-маршруты /v1/orders/*.

Все эндпойнты реальны, кроме GET /{order_id}/track: положение курьера и
точный ETA отдаёт сервис tracking (WebSocket + Redis), пока он не готов —
там осталась заглушка с пометкой в description.

Права: создание/quote — только клиент; карточка — участники (клиент,
назначенный курьер, админ); списки — клиент свои, админ все; PATCH и отмена —
клиент-владелец/админ. Проверки прав и переходов — в service-слое
(см. app/modules/orders/service.py), api мапит ошибки в 401/403/404/409.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from common.enums import OrderStatus
from common.event_models import Address
from app.dependencies import get_db_session, get_token_data
from app.modules.admin.routing import (
    DispatchRouting,
    RoutingUnavailableError,
    get_routing,
)
from app.modules.admin.schemas import OrderRouteResponse
from app.modules.orders.geocoder import (
    DispatchGeocoder,
    GeocodeNotFoundError,
    GeocoderUnavailableError,
    get_geocoder,
)
from app.modules.orders.pricing import calculate_price
from app.modules.orders.schemas import (
    CancelOrderRequest,
    CreateOrderRequest,
    OrderListResponse,
    OrderQuoteResponse,
    OrderResponse,
    OrderShortResponse,
    OrderTrackResponse,
    QuoteRequest,
    UpdateOrderRequest,
)
from app.modules.orders.service import (
    AccessDeniedError,
    OrderNotFoundError,
    OrderService,
    StatusConflictError,
)

router = APIRouter(prefix="/v1/orders", tags=["orders"])


async def get_current_user(token_data=Depends(get_token_data)) -> tuple[int, str]:
    """(user_id, role) из проверенного Bearer JWT (общая 401-логика —
    app/dependencies.py: auto_error=False, подпись, срок, тип, отзыв jti)."""
    role_value = (
        token_data.role.value if hasattr(token_data.role, "value") else token_data.role
    )
    return token_data.user_id, role_value


def _require_role(role: str, allowed: tuple[str, ...]) -> None:
    """403, если роль не входит в список допущенных к мутации."""
    if role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role {role!r} is not allowed for this action",
        )


def _card(order) -> OrderResponse:
    """ORM → карточка. price_rub вычисляется на лету и подкладывается в
    объект как обычный python-атрибут (не колонка БД) — так from_attributes
    валидация его видит."""
    calc = calculate_price(
        Address.model_validate(order.pickup),
        Address.model_validate(order.dropoff),
        order.parcel.get("size", "M"),
    )
    order.price_rub = calc.price_rub
    return OrderResponse.model_validate(order)


def _short(order) -> OrderShortResponse:
    """ORM → строка списка (короткое представление + цена)."""
    calc = calculate_price(
        Address.model_validate(order.pickup),
        Address.model_validate(order.dropoff),
        order.parcel.get("size", "M"),
    )
    return OrderShortResponse(
        id=order.id,
        status=order.status,
        recipient_name=order.recipient.get("name", ""),
        dropoff_text=order.dropoff.get("text", ""),
        price_rub=calc.price_rub,
        created_at=order.created_at,
    )


def _conflict(e: StatusConflictError) -> JSONResponse:
    """409 с телом контракта {code, current_status, reason} (соглашение internal-api)."""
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


def _geocode_error(exc: GeocodeNotFoundError | GeocoderUnavailableError) -> HTTPException:
    """Ошибки резолва адреса через геокодер dispatch в HTTP-коды core.

    422 — адрес не геокодирован (found=false: не найден/вне зоны/геокодер
    деградировал и вернул 200 без координат); 503 — dispatch недоступен
    (сеть/таймаут/5xx) — запрос можно повторить позже.
    """
    if isinstance(exc, GeocodeNotFoundError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Could not geocode address: {exc}",
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Geocoder service is unavailable",
    )


# ВАЖНО: /quote регистрируется до /{order_id}, иначе FastAPI сматчит
# POST /v1/orders/quote как order_id="quote" и отдаст 422.


@router.post(
    "/quote",
    response_model=OrderQuoteResponse,
    summary="Расчёт стоимости и ETA (предпросмотр)",
    description="Считает стоимость и оценку времени для формы нового заказа "
                "БЕЗ создания заказа: база + за каждый начавшийся км × "
                "коэффициент размера (S/M/L); расстояние — по прямой между "
                "точками забора и доставки. Адрес можно передать только "
                "текстом (`text`) — координаты получит геокодер dispatch "
                "(`POST /internal/routing/geocode`); если `lat`/`lon` уже "
                "переданы, используются они. Точный ETA придёт событием "
                "`order.eta_changed` после создания, здесь — запасной расчёт. "
                "Только роль `client`.",
    responses={
        422: {
            "description": "Адрес не удалось геокодировать (проверьте адрес)",
            "content": {"application/json": {
                "example": {"detail": "Could not geocode address: Неизвестный адрес"}}},
        },
        503: {
            "description": "Сервис геокодирования (dispatch) недоступен",
            "content": {"application/json": {
                "example": {"detail": "Geocoder service is unavailable"}}},
        },
    },
)
async def quote_order(
    req: QuoteRequest,
    user: tuple[int, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    geocoder: DispatchGeocoder = Depends(get_geocoder),
) -> OrderQuoteResponse:
    """Расчёт без записи в БД; адреса без координат резолвит геокодер."""
    user_id, role = user
    _require_role(role, ("client",))
    service = OrderService(db, geocoder)
    try:
        calc = await service.quote(req)
    except (GeocodeNotFoundError, GeocoderUnavailableError) as e:
        raise _geocode_error(e) from e
    return OrderQuoteResponse(
        price_rub=calc.price_rub,
        distance_km=calc.distance_km,
        eta_minutes=calc.eta_minutes,
        size=req.parcel.size,
    )


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать заказ (клиент)",
    description="""
Создаёт заказ от лица авторизованного клиента: заказ, запись в журнале
статусов и событие `order.created` в outbox пишутся ОДНОЙ транзакцией
(откат не оставляет полузаписей). Стоимость считается на лету и не хранится.

Адреса (`pickup`/`dropoff`) принимаются текстом: если `lat`/`lon` не
переданы, core до записи заказа получает координаты у геокодера dispatch
(`POST /internal/routing/geocode`, кэш и проверка зоны — в dispatch).
Переданные координаты (карта/старый клиент) используются как есть.
Ошибка геокодера → `422`, недоступность dispatch → `503`, запись не создаётся.

Только роль `client` (партнёры создают заказы через свой модуль по api-key,
админ заказы не создаёт).
""",
    responses={
        401: {
            "description": "Токен не передан, невалиден или истёк",
            "content": {"application/json": {
                "example": {"detail": "Invalid or expired token"}}},
        },
        403: {
            "description": "Роль не client",
            "content": {"application/json": {
                "example": {"detail": "Role 'admin' is not allowed for this action"}}},
        },
        422: {
            "description": "Адрес не удалось геокодировать (проверьте адрес)",
            "content": {"application/json": {
                "example": {"detail": "Could not geocode address: Неизвестный адрес"}}},
        },
        503: {
            "description": "Сервис геокодирования (dispatch) недоступен",
            "content": {"application/json": {
                "example": {"detail": "Geocoder service is unavailable"}}},
        },
    },
)
async def create_order(
    req: CreateOrderRequest,
    user: tuple[int, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    geocoder: DispatchGeocoder = Depends(get_geocoder),
) -> OrderResponse:
    user_id, role = user
    _require_role(role, ("client",))
    service = OrderService(db, geocoder)
    try:
        order = await service.create_order(req, user_id)
    except (GeocodeNotFoundError, GeocoderUnavailableError) as e:
        raise _geocode_error(e) from e
    return _card(order)


@router.get(
    "",
    response_model=OrderListResponse,
    summary="Список заказов (клиент — свои, админ — все)",
    description="""
Пагинированный список заказов. Клиент видит только СВОИ заказы, админ —
все (проверка права «клиент видит только свои» — в service-слое).

Фильтры:
- `scope=active` — в работе (created/assigned/picked_up/in_transit);
- `scope=history` — завершённые (delivered/cancelled);
- без scope — все; `status` уточняет конкретный статус внутри скоупа.

Курьеру список закрыт (403): его заказы — GET /v1/couriers/orders.
""",
)
async def list_orders(
    user: tuple[int, str] = Depends(get_current_user),
    page: int = Query(1, ge=1, examples=[1]),
    page_size: int = Query(20, ge=1, le=100, examples=[20]),
    scope: str | None = Query(
        None,
        pattern="^(active|history)$",
        examples=["active"],
        description="active — в работе, history — завершённые",
    ),
    status_filter: OrderStatus | None = Query(
        None, alias="status", examples=["in_transit"]
    ),
    db: AsyncSession = Depends(get_db_session),
) -> OrderListResponse:
    user_id, role = user
    service = OrderService(db)
    try:
        orders, total = await service.list_orders(
            user_id,
            role,
            scope=scope,
            status_filter=status_filter,
            page=page,
            page_size=page_size,
        )
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    return OrderListResponse(
        items=[_short(o) for o in orders],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Карточка заказа (участники: клиент, назначенный курьер, админ)",
    description="""
Возвращает полную карточку заказа по id (со стоимостью, вычисляемой на лету).
Требуется Bearer JWT.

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
        raise _not_found()
    return _card(order)


@router.patch(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Изменить заказ (до «Забран»)",
    description="""
Изменение содержимого доставки: адреса, посылка, получатель, комментарий.
Доступно, пока заказ в статусе `created`/`assigned` — после «Забран»
посылка уже у курьера и изменение отклоняется `409` (`order_not_editable`).

Права: клиент-владелец или админ. Событие не публикуется — контракта
`order.updated` нет, а контракты меняются только через PR в `common`.
Адреса в `pickup`/`dropoff` можно передать только текстом — координаты
резолвит геокодер dispatch (как при создании); ошибка геокодера → `422`,
недоступность → `503`, заказ не меняется.
""",
    responses={
        401: {
            "description": "Токен не передан, невалиден или истёк",
            "content": {"application/json": {
                "example": {"detail": "Invalid or expired token"}}},
        },
        403: {
            "description": "Роль не допущена (курьер) или чужой профиль",
            "content": {"application/json": {
                "example": {"detail": "Courier role cannot edit orders"}}},
        },
        404: {
            "description": "Заказ не существует или не ваш (не раскрываем)",
            "content": {"application/json": {
                "example": {"detail": "Order not found"}}},
        },
        409: {
            "description": "Заказ уже «Забран»/в пути/завершён — изменение недоступно",
            "content": {"application/json": {
                "example": {
                    "code": "order_not_editable",
                    "current_status": "picked_up",
                    "reason": "Order can be edited only before pickup",
                }}},
        },
        422: {
            "description": "Адрес не удалось геокодировать (проверьте адрес)",
            "content": {"application/json": {
                "example": {"detail": "Could not geocode address: Неизвестный адрес"}}},
        },
        503: {
            "description": "Сервис геокодирования (dispatch) недоступен",
            "content": {"application/json": {
                "example": {"detail": "Geocoder service is unavailable"}}},
        },
    },
)
async def update_order(
    order_id: int,
    req: UpdateOrderRequest,
    user: tuple[int, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    geocoder: DispatchGeocoder = Depends(get_geocoder),
) -> OrderResponse:
    user_id, role = user
    service = OrderService(db, geocoder)
    try:
        order = await service.update_order(order_id, user_id, role, req)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except OrderNotFoundError:
        raise _not_found()
    except StatusConflictError as e:
        return _conflict(e)  # type: ignore[return-value]
    except (GeocodeNotFoundError, GeocoderUnavailableError) as e:
        raise _geocode_error(e) from e
    return _card(order)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Отменить заказ (клиент/админ)",
    description="""
Отмена с ОБЯЗАТЕЛЬНОЙ причиной. Клиент отменяет свой заказ до «Забран»
(после — `409`); админ — на любом статусе, кроме «Доставлен». Курьер
заказы не отменяет (`403`).

История и событие `order.status_changed` (new_status=`cancelled`,
comment=причина) пишутся одной транзакцией.
""",
    responses={
        401: {
            "description": "Токен не передан, невалиден или истёк",
            "content": {"application/json": {
                "example": {"detail": "Invalid or expired token"}}},
        },
        403: {
            "description": "Роль не допущена (курьер / партнёр без JWT)",
            "content": {"application/json": {
                "example": {"detail": "Courier role required to cancel orders"}}},
        },
        404: {
            "description": "Заказ не существует или не ваш",
            "content": {"application/json": {
                "example": {"detail": "Order not found"}}},
        },
        409: {
            "description": "Отмена недопустима по статус-машине (например, после «Забран»)",
            "content": {"application/json": {
                "example": {
                    "code": "invalid_transition",
                    "current_status": "picked_up",
                    "reason": "'client' не может отменить заказ в статусе 'picked_up'",
                }}},
        },
    },
)
async def cancel_order(
    order_id: int,
    req: CancelOrderRequest,
    user: tuple[int, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> OrderResponse:
    user_id, role = user
    service = OrderService(db)
    try:
        order = await service.cancel_order(order_id, user_id, role, req.reason)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except OrderNotFoundError:
        raise _not_found()
    except StatusConflictError as e:
        return _conflict(e)  # type: ignore[return-value]
    return _card(order)


@router.get(
    "/{order_id}/route",
    response_model=OrderRouteResponse,
    summary="Маршрут курьера по заказу",
    description="""
Маршрут курьера, назначенного на заказ (геометрия OSRM из dispatch,
`GET /internal/routing/{courier_id}`): GeoJSON LineString в порядке
`[lon, lat]`, остановки, расстояние, длительность и флаг `degraded`
(OSRM недоступен — dispatch вернул прямые отрезки).

Доступно участникам заказа: клиенту-владельцу, назначенному курьеру и
администратору. Карта в мобильном приложении рисует эту геометрию вместо
схематичной прямой. Маршрут общий на все активные заказы курьера
(в `stops` — все его остановки).

- 404 — заказа нет / он не ваш, курьер не назначен или маршрут ещё не
  построен (dispatch ответил 404);
- 503 — сервис маршрутов dispatch недоступен (запрос можно повторить).
""",
    responses={
        401: {"description": "Токен не передан, невалиден или истёк"},
        404: {"description": "Заказ не найден, курьер не назначен или маршрут не построен"},
        503: {"description": "Сервис маршрутов dispatch недоступен"},
    },
)
async def order_route(
    order_id: int,
    user: tuple[int, str] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    routing: DispatchRouting = Depends(get_routing),
) -> OrderRouteResponse:
    """Маршрут курьера по заказу для карты в мобильном приложении."""
    user_id, role = user
    service = OrderService(db)
    try:
        order = await service.get_for_user(order_id, user_id, role)
    except AccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except OrderNotFoundError:
        raise _not_found()

    if order.courier_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order has no assigned courier",
        )

    try:
        route = await routing.get_route(order.courier_id)
    except RoutingUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Routing service is unavailable",
        )
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order route not built yet",
        )

    return OrderRouteResponse(order_id=order.id, **route.model_dump())


@router.get(
    "/{order_id}/track",
    response_model=OrderTrackResponse,
    summary="Отследить заказ",
    description="Текущая геопозиция курьера и ETA для заказа в доставке. "
                "**(заглушка)** — реальное положение и ETA отдаёт сервис "
                "tracking (WebSocket + Redis); эндпойнт останется как "
                "REST-фолбэк для карточки заказа.",
)
def track_order(order_id: int) -> OrderTrackResponse:
    return OrderTrackResponse(
        order_id=order_id,
        status=OrderStatus.IN_TRANSIT,
        courier_lat=59.9300,
        courier_lon=30.3400,
        eta_minutes=25,
    )
