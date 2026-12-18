from __future__ import annotations

from typing import Any

from common.events import (
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)


def webhook_status(event_type: str, payload: dict[str, Any]) -> str | None:
    if event_type in (ORDER_CREATED, ORDER_RELEASED):
        return "created"
    if event_type == ORDER_ASSIGNED:
        return "assigned"
    if event_type == ORDER_STATUS_CHANGED:
        new_status = payload.get("new_status")
        return None if new_status in (None, "assigned") else new_status
    return None


def plan_webhook(event_type: str, payload: dict[str, Any], occurred_at: str) -> tuple[int, dict[str, Any]] | None:
    """(id партнёра, тело вебхука) или None. Шлём только по заказам партнёров и только по рабочим (is_test не шлём)."""
    order = payload.get("order") or {}
    if not order or order.get("is_test") or not order.get("partner_id"):
        return None
    status = webhook_status(event_type, payload)
    if status is None:
        return None
    body = {
        "external_id": order.get("external_id"),
        "order_id": order["order_id"],
        "status": status,
        "ts": occurred_at,
    }
    return int(order["partner_id"]), body
