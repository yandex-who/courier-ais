"""
Слой логики модуля reports (M6 — задача 16 плана): агрегаты за период + CSV.

Только не-тестовые заказы (НЭ8): тестовый ключ партнёра — это проверки
интеграции, в отчёты и средние они не попадают. Среднее время доставки —
только по «Доставлен» (момент перехода из журнала минус created_at;
отменённые и незавершённые не учитываются).

CSV — UTF-8 с BOM, разделитель «;», русские заголовки и русские подписи
статусов: файл открывается в русском Excel без настройки импорта (запятая
съедала бы колонки — запятые встречаются в адресах). Имя файла отдаётся в
Content-Disposition (Паша: «Скачать CSV» из заголовка ответа).
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Optional

from app.modules.orders.pricing import calculate_price
from app.modules.orders.repository import OrderRepository, as_utc
from app.modules.reports.repository import ReportsRepository, period_bounds
from app.modules.reports.schemas import OrdersReportResponse
from common.enums import OrderStatus
from common.event_models import Address

# Русские подписи статусов для CSV (JSON/OpenAPI отдают значения enum).
STATUS_TITLES: dict[str, str] = {
    OrderStatus.CREATED.value: "Создан",
    OrderStatus.ASSIGNED.value: "Назначен",
    OrderStatus.PICKED_UP.value: "Забран",
    OrderStatus.IN_TRANSIT.value: "В пути",
    OrderStatus.DELIVERED.value: "Доставлен",
    OrderStatus.CANCELLED.value: "Отменён",
}

# Строки CSV (порядок фиксирован: заголовок и данные собираются одним
# списком колонок — разъехаться не могут).
CSV_COLUMNS = [
    "Номер заказа",
    "Создан",
    "Статус",
    "Доставлен",
    "Время доставки, мин",
    "Получатель",
    "Телефон получателя",
    "Откуда",
    "Куда",
    "Цена, руб.",
    "Клиент (id)",
    "Партнёр (id)",
    "Внешний номер",
]

# BOM UTF-8: Excel без него читает кириллицу кракозябрами (план М6: «CSV с
# UTF-8 BOM»).
UTF8_BOM = "\ufeff"


class ReportsService:
    """Агрегированный отчёт по заказам за период + выгрузка CSV."""

    def __init__(self, session) -> None:
        self.session = session
        self.repo = ReportsRepository(session)
        # delivered_durations — общий запрос orders+status_history: его
        # использует и дашборд admin (один источник правила «среднее только
        # по Доставлен»).
        self.orders = OrderRepository(session)

    # ------------------------------------------------------------------
    # JSON-агрегаты
    # ------------------------------------------------------------------

    async def orders_report(
        self, date_from: date, date_to: date
    ) -> OrdersReportResponse:
        """Агрегаты по заказам, созданным в периоде (is_test=False, НЭ8)."""
        from datetime import datetime, timezone

        by_status = await self.repo.counts_by_status(date_from, date_to)
        delivered = by_status.get(OrderStatus.DELIVERED.value, 0)
        cancelled = by_status.get(OrderStatus.CANCELLED.value, 0)
        in_progress = sum(
            by_status.get(s.value, 0)
            for s in (
                OrderStatus.CREATED,
                OrderStatus.ASSIGNED,
                OrderStatus.PICKED_UP,
                OrderStatus.IN_TRANSIT,
            )
        )

        # Среднее время доставки — только по доставленным (план М6).
        start, end = period_bounds(date_from, date_to)
        durations = await self.orders.delivered_durations(
            created_from=start, created_to=end
        )
        avg_minutes: Optional[float] = None
        if durations:
            avg_minutes = round(
                sum(minutes for _, minutes in durations) / len(durations), 1
            )

        return OrdersReportResponse(
            date_from=date_from,
            date_to=date_to,
            total_orders=sum(by_status.values()),
            by_status=by_status,
            in_progress=in_progress,
            delivered=delivered,
            cancelled=cancelled,
            avg_delivery_minutes=avg_minutes,
            generated_at=datetime.now(timezone.utc),
        )

    # ------------------------------------------------------------------
    # CSV
    # ------------------------------------------------------------------

    async def orders_csv(
        self, date_from: date, date_to: date
    ) -> tuple[str, str]:
        """(filename, text): построчная выгрузка заказов периода.

        Каждая строка — один заказ (не тестовый): номер, даты, статус,
        время доставки (только для доставленных), получатель, адреса,
        цена (вычисляется на лету, как в карточке), источник. is_test в
        выгрузку не попадает вовсе (НЭ8: «в отчётах тестовых нет»).
        """
        orders = await self.repo.list_orders(date_from, date_to)
        delivered_at = await self.repo.delivered_at_map(date_from, date_to)

        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        writer.writerow(CSV_COLUMNS)
        for order in orders:
            d_at = delivered_at.get(order.id)
            minutes: Optional[float] = None
            if d_at is not None:
                minutes = round(
                    (as_utc(d_at) - as_utc(order.created_at)).total_seconds() / 60,
                    1,
                )
            price = calculate_price(
                Address.model_validate(order.pickup),
                Address.model_validate(order.dropoff),
                order.parcel.get("size", "M"),
            )
            status_value = (
                order.status.value if hasattr(order.status, "value") else order.status
            )
            writer.writerow(
                [
                    order.id,
                    _fmt_dt(order.created_at),
                    STATUS_TITLES.get(status_value, status_value),
                    _fmt_dt(d_at) if d_at is not None else "",
                    minutes if minutes is not None else "",
                    order.recipient.get("name", ""),
                    order.recipient.get("phone", ""),
                    order.pickup.get("text", ""),
                    order.dropoff.get("text", ""),
                    price.price_rub,
                    order.client_id if order.client_id is not None else "",
                    order.partner_id if order.partner_id is not None else "",
                    order.external_id if order.external_id is not None else "",
                ]
            )

        filename = f"orders_report_{date_from:%Y-%m-%d}_{date_to:%Y-%m-%d}.csv"
        return filename, UTF8_BOM + buf.getvalue()


def _fmt_dt(dt: datetime) -> str:
    """Дата-время для CSV: ДД.ММ.ГГГГ ЧЧ:ММ (UTC)."""
    return as_utc(dt).strftime("%d.%m.%Y %H:%M")
