"""
Pydantic-схемы модуля admin (администрирование, M5 — задачи 12–13 плана).

ID — int. Локальных enum-копий нет: OrderStatus/Initiator — из common.enums.
Статусы пользователя/партнёра — строки ('active'/'blocked'/'rejected',
'pending'): в common.enums их нет, словарь значений — модель User/Partner
(см. list_on_shift_active в репозитории couriers).

Заявка курьера идентифицируется по users.id: профиль core.couriers ещё не
создан (approve его создаёт). Заявка партнёра — по partners.id.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from common.enums import Initiator, OrderStatus


# =====================================================================
# Заявки курьеров (модерация)
# =====================================================================

class PendingCourierResponse(BaseModel):
    """Заявка курьера на модерации.

    user_id — идентификатор заявки (users.id): у курьера ещё нет профиля
    в core.couriers, approve/reject принимают именно это число.
    created_at — момент регистрации (он же момент подачи заявки).
    """
    user_id: int = Field(..., examples=[42])
    name: str = Field(..., examples=["Пётр Петров"])
    phone: str = Field(..., examples=["+79111234567"])
    email: str = Field(..., examples=["peter@example.com"])
    status: str = Field("active", examples=["active"])
    created_at: datetime


class PendingCouriersListResponse(BaseModel):
    """Список заявок курьеров на модерации."""
    items: list[PendingCourierResponse]
    total: int = Field(0, examples=[1])


class ApproveCourierRequest(BaseModel):
    """Одобрение заявки курьера. note — служебный комментарий (в лог)."""
    note: Optional[str] = Field(None, max_length=500, examples=["Проверен паспорт"])


class RejectCourierRequest(BaseModel):
    """Отклонение заявки курьера: причина обязательна (в лог + админ-панель)."""
    reason: str = Field(..., min_length=1, max_length=500, examples=["Некорректные данные"])


class CourierModerationResponse(BaseModel):
    """Результат модерации заявки курьера.

    courier_id — созданный профиль (core.couriers.id) после approve;
    при reject — None (профиля так и не появилось).
    """
    user_id: int = Field(..., examples=[42])
    action: str = Field(..., examples=["approved", "rejected"])
    user_status: str = Field(..., examples=["active", "rejected"])
    courier_id: Optional[int] = Field(None, examples=[12])


# =====================================================================
# Заявки партнёров (модерация)
# =====================================================================

class PendingPartnerResponse(BaseModel):
    """Заявка партнёра на модерации (partners.status == 'pending')."""
    partner_id: int = Field(..., examples=[5])
    name: str = Field(..., examples=["Магазин «Ромашка»"])
    status: str = Field("pending", examples=["pending"])
    created_at: datetime


class PendingPartnersListResponse(BaseModel):
    """Список заявок партнёров на модерации."""
    items: list[PendingPartnerResponse]
    total: int = Field(0, examples=[1])


class ApprovePartnerRequest(BaseModel):
    """Одобрение заявки партнёра. note — служебный комментарий (в лог)."""
    note: Optional[str] = Field(None, max_length=500, examples=["Договор подписан"])


class RejectPartnerRequest(BaseModel):
    """Отклонение заявки партнёра: причина обязательна."""
    reason: str = Field(..., min_length=1, max_length=500, examples=["Не указан ИНН"])


class BlockPartnerRequest(BaseModel):
    """Блокировка партнёра: причина обязательна (X-API-Key начнёт получать 403,
    как только модуль partners реализует проверку ключа по БД — M4)."""
    reason: str = Field(..., min_length=1, max_length=500, examples=["Нарушение лимитов"])


class PartnerModerationResponse(BaseModel):
    """Результат модерации/блокировки партнёра."""
    partner_id: int = Field(..., examples=[5])
    action: str = Field(..., examples=["approved", "rejected", "blocked", "unblocked"])
    partner_status: str = Field(..., examples=["active", "rejected", "blocked"])


# =====================================================================
# Блокировка пользователей
# =====================================================================

class BlockUserRequest(BaseModel):
    """Блокировка пользователя: причина обязательна.

    Для курьера с профилем — его заказы в «Назначен» возвращаются в
    «Создан» (order.released, notify шлёт клиентам «заказ снят с курьера»).
    """
    reason: str = Field(..., min_length=1, max_length=500, examples=["Нарушение правил"])


class UnblockUserRequest(BaseModel):
    """Разблокировка пользователя. note — служебный комментарий (в лог)."""
    note: Optional[str] = Field(None, max_length=500, examples=["Разобрались"])


class BlockUserResponse(BaseModel):
    """Результат блокировки: released_orders — id заказов, снятых с курьера
    (пусто, если пользователь не курьер или назначенных не было)."""
    user_id: int = Field(..., examples=[42])
    status: str = Field("blocked", examples=["blocked"])
    released_orders: list[int] = Field(default_factory=list, examples=[[15, 16]])


class UnblockUserResponse(BaseModel):
    """Результат разблокировки: пользователь снова «Активна»."""
    user_id: int = Field(..., examples=[42])
    status: str = Field("active", examples=["active"])


# =====================================================================
# Ручное переназначение заказа
# =====================================================================

class ReassignRequest(BaseModel):
    """Ручное переназначение администратором: новый курьер (core.couriers.id)
    и причина обязательны. После переназначения заказ получает
    auto_assign_disabled=true (ФТ-44) — автоназначение его больше не трогает."""
    new_courier_id: int = Field(..., gt=0, examples=[5])
    reason: str = Field(..., min_length=1, max_length=500, examples=["Курьер не выходит на связь"])


class ReassignResponse(BaseModel):
    """Результат переназначения.

    previous_courier_id — курьер, с которого заказ сняли (None, если заказ
    был «Создан» и курьера не было). Статус после операции — assigned.
    """
    order_id: int = Field(..., examples=[15])
    status: OrderStatus = Field(OrderStatus.ASSIGNED, examples=[OrderStatus.ASSIGNED])
    courier_id: int = Field(..., examples=[5])
    previous_courier_id: Optional[int] = Field(None, examples=[12])
    auto_assign_disabled: bool = Field(True, examples=[True])


# =====================================================================
# Проблемные заказы (задача 13)
# =====================================================================

class ProblematicOrderResponse(BaseModel):
    """Заказ, требующий внимания диспетчера, с кодами причин.

    reasons — список кодов (может быть несколько):
    - no_courier        — «Создан» дольше PROBLEM_CREATED_MINUTES без курьера;
    - expected_at_overdue — просрочено ожидаемое время доставки;
    - no_courier_geo    — у назначенного курьера нет свежего положения
                          в tracking (доставка стоит на месте или курьер
                          «пропал»).
    """
    id: int = Field(..., examples=[15])
    status: OrderStatus = Field(..., examples=[OrderStatus.CREATED])
    courier_id: Optional[int] = Field(None, examples=[12])
    recipient_name: str = Field(..., examples=["Анна Петрова"])
    dropoff_text: str = Field(..., examples=["Невский пр., д. 28"])
    created_at: datetime
    expected_at: Optional[datetime] = None
    age_minutes: int = Field(..., ge=0, examples=[25])
    reasons: list[str] = Field(..., examples=[["no_courier"]])


class ProblematicOrdersListResponse(BaseModel):
    """Список проблемных заказов (не тестовые, НЭ8)."""
    items: list[ProblematicOrderResponse]
    total: int = Field(0, examples=[1])
    generated_at: datetime


# =====================================================================
# Поиск и карточка заказа с историей (задача 13)
# =====================================================================

class AdminOrderListItem(BaseModel):
    """Строка админ-таблицы заказов (поиск по номеру/телефону/адресу).

    Тестовые заказы включаются намеренно: поиск — операционный инструмент,
    администратор должен находить любые заказы (в отчётах тестовых нет — НЭ8).
    """
    id: int = Field(..., examples=[1050])
    status: OrderStatus = Field(..., examples=[OrderStatus.IN_TRANSIT])
    courier_id: Optional[int] = Field(None, examples=[12])
    recipient_name: str = Field(..., examples=["Анна Петрова"])
    recipient_phone: str = Field(..., examples=["+79112345678"])
    dropoff_text: str = Field(..., examples=["Невский пр., д. 28"])
    is_test: bool = Field(False, examples=[False])
    price_rub: float = Field(..., ge=0, examples=[259.0])
    created_at: datetime


class AdminOrderListResponse(BaseModel):
    """Результат поиска заказов (пагинация как в /v1/orders)."""
    items: list[AdminOrderListItem]
    total: int = Field(0, examples=[1])
    page: int = Field(1, examples=[1])
    page_size: int = Field(20, examples=[20])


class OrderHistoryItem(BaseModel):
    """Один переход статуса заказа (AntD Timeline в admin-web)."""
    id: int = Field(..., examples=[33])
    from_status: Optional[OrderStatus] = Field(None, examples=[None])
    to_status: OrderStatus = Field(..., examples=[OrderStatus.CREATED])
    initiator: Initiator = Field(..., examples=[Initiator.CLIENT])
    initiator_id: Optional[int] = Field(None, examples=[42])
    reason: Optional[str] = Field(None, examples=["Передумал"])
    created_at: datetime


class OrderHistoryResponse(BaseModel):
    """История статусов заказа для карточки администратора."""
    order_id: int = Field(..., examples=[15])
    items: list[OrderHistoryItem]
    total: int = Field(0, examples=[3])


# =====================================================================
# Маршрут заказа (геометрия из dispatch)
# =====================================================================

class RouteStop(BaseModel):
    """Остановка маршрута курьера (забор или доставка заказа).

    stop_type — "pickup" | "dropoff"; seq — порядок в маршруте (с 1).
    """
    order_id: int = Field(..., examples=[1050])
    stop_type: str = Field(..., examples=["pickup"])
    address_text: str = Field(..., examples=["Невский пр., д. 28"])
    lat: float = Field(..., ge=-90, le=90, examples=[59.9355])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3257])
    seq: int = Field(..., ge=1, examples=[1])
    degraded: bool = Field(False, examples=[False])


class LineStringGeometry(BaseModel):
    """Геометрия маршрута в формате GeoJSON: координаты [lon, lat]."""
    type: Literal["LineString"] = "LineString"
    coordinates: list[tuple[float, float]]


class CourierRoute(BaseModel):
    """Маршрут курьера из dispatch (контракт GET /internal/routing/{courier_id})."""
    courier_id: int = Field(..., examples=[12])
    distance_km: float = Field(..., examples=[12.5])
    duration_min: int = Field(..., examples=[35])
    degraded: bool = Field(False, examples=[False])
    stops: list[RouteStop]
    geometry: Optional[LineStringGeometry] = None
    built_at: str = Field(..., examples=["2026-12-07T12:00:00+00:00"])


class OrderRouteResponse(BaseModel):
    """Маршрут курьера для карты заказа в admin-web.

    order_id — запрошенный заказ; courier_id — его курьер (маршрут общий
    на все заказы курьера, в stops — все его остановки). geometry —
    GeoJSON LineString [lon, lat]; None — dispatch не вернул геометрию.
    degraded=true — OSRM недоступен, dispatch построил прямые отрезки.
    """
    order_id: int = Field(..., examples=[15])
    courier_id: int = Field(..., examples=[12])
    distance_km: float = Field(..., examples=[12.5])
    duration_min: int = Field(..., examples=[35])
    degraded: bool = Field(False, examples=[False])
    stops: list[RouteStop]
    geometry: Optional[LineStringGeometry] = None
    built_at: str = Field(..., examples=["2026-12-07T12:00:00+00:00"])


# =====================================================================
# Дашборд (задача 13)
# =====================================================================

class DashboardResponse(BaseModel):
    """Сводка для дашборда администратора.

    Все метрики — только по не-тестовым заказам (НЭ8) и «активным»
    пользователям-курьерам (заблокированные не считаются свободными).
    avg_delivery_minutes — среднее время «создание → Доставлен» по всем
    доставленным (не тестовым); None — доставленных ещё нет. Среднее —
    только по «Доставлен» (задача 13), отменённые не учитываются.
    """
    orders_active: int = Field(0, examples=[12])
    orders_in_transit: int = Field(0, examples=[5])
    orders_delivered: int = Field(0, examples=[120])
    couriers_free: int = Field(0, examples=[8])
    couriers_busy: int = Field(0, examples=[4])
    couriers_ending: int = Field(0, examples=[1])
    couriers_off: int = Field(0, examples=[20])
    pending_moderation: int = Field(0, examples=[2])
    problematic_orders: int = Field(0, examples=[1])
    avg_delivery_minutes: Optional[float] = Field(None, examples=[42.5])
    updated_at: datetime
