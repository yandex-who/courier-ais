"""
Pydantic-схемы модуля couriers (курьеры и смены).

ShiftStatus/OrderStatus берём из common.enums. Address — из common.event_models.
ID — int.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from common.enums import OrderStatus, ShiftStatus


class AvailableCourierResponse(BaseModel):
    """GET /internal/couriers/available — один кандидат автоназначения.

    Контракт dispatch (assignment/gateways.CoreCourier): courier_id —
    core.couriers.id (не users.id!); shift_status — free/busy (ending и
    off не возвращаются вовсе: оба не получают новых заказов);
    active_orders — заказы в assigned/picked_up/in_transit; строка
    попадает в ответ только при active_orders < max_active_orders.

    degraded (задача 10): True — у курьера нет СВЕЖИХ координат в tracking
    (нет точки / TTL истёк / tracking недоступен). Курьер остаётся в списке
    (недоступность tracking — не 500), но dispatch в SelectCourier его
    отфильтрует: без свежего положения выбрать курьера нельзя. Поле
    опционально для обратной совместимости: старый dispatch без поля
    работает как раньше (gateways читает только 4 контрактных поля).
    """
    courier_id: int = Field(..., examples=[7])
    shift_status: ShiftStatus = Field(..., examples=[ShiftStatus.FREE])
    active_orders: int = Field(..., ge=0, examples=[1])
    max_active_orders: int = Field(..., ge=1, examples=[10])
    degraded: bool = Field(False, examples=[False])


class StartShiftResponse(BaseModel):
    """Ответ на запуск смены.

    active_orders/max_active_orders — счётчик заказов из ответа для
    мобильного экрана смены (план, блок Паши задача 6: «статус из ответа
    API + счётчик заказов»): курьер видит, сколько ещё заказов может взять.
    """
    courier_id: int = Field(..., examples=[12])
    shift_status: ShiftStatus = Field(ShiftStatus.FREE, examples=[ShiftStatus.FREE])
    active_orders: int = Field(0, ge=0, examples=[0])
    max_active_orders: int = Field(10, ge=1, examples=[10])
    started_at: datetime


class EndShiftResponse(BaseModel):
    """Ответ на завершение смены (счётчики — как в StartShiftResponse).

    shift_status: `off` — смену закрыли сразу (активных заказов не было);
    `ending` — «заканчивает смену» с активными заказами: они остаются за
    курьером, новых не приходит, и смена закроется сама (`off`), когда
    последний заказ доставлен/отменён/снят (репорт Макара). Счётчик
    active_orders показывает, сколько заказов осталось довезти.

    ended_at — время обработки этого запроса shift/end. При `ending` смена
    ещё не закрыта: фактическое закрытие произойдёт позже и отдельного
    поля «время автозакрытия» в контракте пока нет.
    """
    courier_id: int = Field(..., examples=[12])
    shift_status: ShiftStatus = Field(
        ShiftStatus.OFF, examples=[ShiftStatus.ENDING]
    )
    active_orders: int = Field(0, ge=0, examples=[2])
    max_active_orders: int = Field(10, ge=1, examples=[10])
    ended_at: datetime


class ShiftStatusResponse(BaseModel):
    """GET /v1/couriers/shift — текущая смена для экрана переключателя.

    Тот же набор полей, что и у start/end: мобильный экран рисует статус
    и счётчик из одного и того же ответа (восстановление после старта
    приложения — без «щёлкать смену, чтобы узнать состояние»). Статусы:
    free/busy — на смене, ending — заканчивает (довозит последние),
    off — не на смене.
    """
    courier_id: int = Field(..., examples=[12])
    shift_status: ShiftStatus = Field(..., examples=[ShiftStatus.FREE])
    active_orders: int = Field(..., ge=0, examples=[3])
    max_active_orders: int = Field(..., ge=1, examples=[10])


class CourierOrderResponse(BaseModel):
    """Заказ, назначенный курьеру (сокращённое представление)."""
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.ASSIGNED])
    recipient_name: str = Field(..., examples=["Иван Иванов"])
    recipient_phone: str = Field(..., examples=["+79111234567"])
    pickup_text: str = Field(..., examples=["Лиговский пр., д. 50"])
    pickup_lat: float = Field(..., examples=[59.92])
    pickup_lon: float = Field(..., examples=[30.36])
    dropoff_text: str = Field(..., examples=["Невский пр., д. 28"])
    lat: float = Field(..., examples=[59.94])
    lon: float = Field(..., examples=[30.33])


class CourierOrdersListResponse(BaseModel):
    """Список назначенных заказов курьера."""
    items: list[CourierOrderResponse]
    total: int = Field(0, examples=[0])


class UpdateOrderStatusRequest(BaseModel):
    """Курьер обновляет статус заказа (Забран / В пути / Доставлен)."""
    target_status: OrderStatus = Field(..., examples=[OrderStatus.PICKED_UP])

    @field_validator("target_status")
    @classmethod
    def _allowed_for_courier(cls, v: OrderStatus) -> OrderStatus:
        if v not in (OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED):
            raise ValueError(
                "courier can only set PICKED_UP, IN_TRANSIT or DELIVERED"
            )
        return v


class RefuseOrderRequest(BaseModel):
    """Курьер отказывается от заказа (до забора посылки)."""
    reason: str = Field(..., max_length=500, examples=["Сломалась машина"])
