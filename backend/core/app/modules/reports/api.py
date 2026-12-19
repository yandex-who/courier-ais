"""
Слой API модуля reports (M6): HTTP-маршруты /v1/reports/*.

Оба эндпойнта — только роль admin (get_current_admin из app/dependencies.py):
отчёты — страница админ-панели; клиенту и курьеру — 403, без токена — 401.

Период — date_from/date_to (YYYY-MM-DD), date_to включительно. Ограничения
периода (422): date_from > date_to; длиннее REPORTS_MAX_PERIOD_DAYS (366 по
умолчанию) — выгрузка «за всё время» не должна вешать БД и браузер.

Заглушек больше нет: агрегаты и CSV считаются по реальным заказам,
is_test=False везде (НЭ8).
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import REPORTS_MAX_PERIOD_DAYS
from app.dependencies import get_current_admin, get_db_session
from app.modules.reports.schemas import OrdersReportResponse
from app.modules.reports.service import ReportsService

router = APIRouter(prefix="/v1/reports", tags=["reports"])


def _validate_period(date_from: date, date_to: date) -> None:
    """422 на кривой период: from > to или длиннее REPORTS_MAX_PERIOD_DAYS."""
    if date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="date_from must be less than or equal to date_to",
        )
    days = (date_to - date_from).days + 1  # оба конца включаются
    if days > REPORTS_MAX_PERIOD_DAYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Period is too long: {days} days, "
                f"max {REPORTS_MAX_PERIOD_DAYS} (env REPORTS_MAX_PERIOD_DAYS)"
            ),
        )


def _get_service(db: AsyncSession = Depends(get_db_session)) -> ReportsService:
    return ReportsService(db)


@router.get(
    "/orders",
    response_model=OrdersReportResponse,
    summary="Отчёт по заказам за период (агрегаты)",
    description="""
Агрегированный отчёт по заказам, созданным в периоде (`date_to`
включается целиком). Только не-тестовые заказы (НЭ8: тестовый ключ —
проверки интеграции, в отчёты они не попадают).

- `by_status` — заказы по каждому статусу;
- `in_progress` — created+assigned+picked_up+in_transit;
- `avg_delivery_minutes` — среднее «создание → Доставлен» по доставленным
  (`null`, если доставленных в периоде нет; отменённые не учитываются).

Коды: `401` — нет токена; `403` — роль не admin; `422` — кривой период
(from > to или длиннее REPORTS_MAX_PERIOD_DAYS).
""",
)
async def orders_report(
    date_from: date = Query(..., examples=["2026-11-01"]),
    date_to: date = Query(..., examples=["2026-11-30"]),
    admin: tuple[int, str] = Depends(get_current_admin),
    service: ReportsService = Depends(_get_service),
) -> OrdersReportResponse:
    _validate_period(date_from, date_to)
    return await service.orders_report(date_from, date_to)


@router.get(
    "/orders/csv",
    summary="Выгрузка заказов за период (CSV, UTF-8 BOM)",
    description="""
Построчная выгрузка: каждая строка — один заказ периода (номер, даты,
статус, время доставки — только для доставленных, получатель, адреса,
цена, источник). Тестовых заказов в выгрузке нет (НЭ8).

Формат: UTF-8 с BOM, разделитель `;`, русские заголовки — файл открывается
в русском Excel без настройки импорта. Имя файла — в `Content-Disposition`
(кнопка «Скачать CSV» берёт его оттуда).
""",
    responses={
        200: {
            "description": "CSV-файл (text/csv; charset=utf-8)",
            "headers": {
                "Content-Disposition": {
                    "description": 'attachment; filename="orders_report_..._.csv"',
                    "schema": {"type": "string"},
                }
            },
        },
        401: {"description": "Нет токена"},
        403: {"description": "Роль не admin"},
        422: {"description": "Кривой период"},
    },
)
async def orders_csv(
    date_from: date = Query(..., examples=["2026-11-01"]),
    date_to: date = Query(..., examples=["2026-11-30"]),
    admin: tuple[int, str] = Depends(get_current_admin),
    service: ReportsService = Depends(_get_service),
) -> Response:
    _validate_period(date_from, date_to)
    filename, text = await service.orders_csv(date_from, date_to)
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
