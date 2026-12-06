"""Слой API модуля reports: HTTP-маршруты. Заглушка для OpenAPI v0."""
from fastapi import APIRouter, Query

router = APIRouter(prefix="/v1/reports", tags=["reports"])


@router.get(
    "/orders",
    summary="Отчёт по заказам за период",
    description="Агрегированный отчёт по заказам за указанный период. Заглушка.",
)
def orders_report(
    date_from: str = Query(..., examples=["2026-11-01"]),
    date_to: str = Query(..., examples=["2026-11-30"]),
) -> dict:
    return {
        "date_from": date_from,
        "date_to": date_to,
        "total_orders": 0,
        "delivered": 0,
        "cancelled": 0,
        "avg_delivery_minutes": 0,
    }
