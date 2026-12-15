from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from common.enums import NotificationType
from common.events import (
    ORDER_ASSIGNED,
    ORDER_CREATED,
    ORDER_ETA_CHANGED,
    ORDER_RELEASED,
    ORDER_STATUS_CHANGED,
)

# Московское время. Смещение вынесено в env, чтобы не тащить tzdata в контейнер.
LOCAL_TZ = timezone(timedelta(hours=int(os.environ.get("NOTIFY_UTC_OFFSET_HOURS", "3"))))

SUBJECTS = {
    NotificationType.ORDER_CREATED.value: "Заказ создан",
    NotificationType.COURIER_ASSIGNED.value: "Назначен курьер",
    NotificationType.COURIER_ON_THE_WAY.value: "Курьер в пути",
    NotificationType.DELIVERED.value: "Заказ доставлен",
    NotificationType.CANCELLED.value: "Заказ отменён",
    NotificationType.ORDER_REMOVED.value: "Изменение по заказу",
    NotificationType.ETA_CHANGED.value: "Время доставки изменилось",
}


@dataclass(frozen=True)
class Planned:
    user_id: int
    order_id: int
    type: str
    text: str


def _short(text: str) -> str:
    return text[:500]


def _fmt_time(value: str | datetime) -> str:
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return moment.astimezone(LOCAL_TZ).strftime("%H:%M")


def plan_notifications(event_type: str, payload: dict[str, Any]) -> list[Planned]:
    """Событие → список уведомлений.

    Получатели — только core.users.id:
    * order.client_id — клиент (всегда users.id);
    * order.courier_user_id — назначенный курьер (users.id, заполняет core);
    * OrderReleased.previous_courier_user_id — снятый курьер (users.id).

    courier_id / previous_courier_id — это core.couriers.id; как user_id их
    использовать нельзя. Если старый producer ещё не заполнил *_user_id,
    курьерское уведомление пропускается, клиентское продолжает работать.
    """
    if event_type == ORDER_ETA_CHANGED:
        return _eta(payload)

    order = payload.get("order") or {}
    if not order or order.get("is_test"):
        return []

    order_id = int(order["order_id"])
    client_id = order.get("client_id")
    courier_user_id = order.get("courier_user_id")
    out: list[Planned] = []

    def add(recipient_user_id: int | None, notification_type: NotificationType, text: str) -> None:
        if recipient_user_id is not None:
            out.append(
                Planned(
                    user_id=int(recipient_user_id),
                    order_id=order_id,
                    type=notification_type.value,
                    text=_short(text),
                )
            )

    def add_client(notification_type: NotificationType, text: str) -> None:
        add(client_id, notification_type, text)

    def add_courier(notification_type: NotificationType, text: str) -> None:
        add(courier_user_id, notification_type, text)

    if event_type == ORDER_CREATED:
        add_client(NotificationType.ORDER_CREATED, f"Заказ №{order_id} создан. Ищем курьера.")

    elif event_type == ORDER_ASSIGNED:
        add_client(
            NotificationType.COURIER_ASSIGNED,
            f"Заказ №{order_id}: курьер назначен и едет к точке забора.",
        )
        pickup = (order.get("pickup") or {}).get("text", "")
        add_courier(
            NotificationType.COURIER_ASSIGNED,
            f"Новый заказ №{order_id}. Забор: {pickup}",
        )

    elif event_type == ORDER_RELEASED:
        add_client(
            NotificationType.ORDER_REMOVED,
            f"Заказ №{order_id}: курьер снят, ищем нового.",
        )
        if payload.get("initiator") != "courier":
            previous_courier_user_id = payload.get("previous_courier_user_id")
            if previous_courier_user_id is not None:
                add(
                    int(previous_courier_user_id),
                    NotificationType.ORDER_REMOVED,
                    f"Заказ №{order_id} снят с вас.",
                )

    elif event_type == ORDER_STATUS_CHANGED:
        status = payload.get("new_status")
        if status == "picked_up":
            add_client(
                NotificationType.COURIER_ON_THE_WAY,
                f"Заказ №{order_id}: курьер забрал посылку.",
            )
        elif status == "in_transit":
            add_client(
                NotificationType.COURIER_ON_THE_WAY,
                f"Заказ №{order_id}: курьер в пути к вам.",
            )
        elif status == "delivered":
            add_client(NotificationType.DELIVERED, f"Заказ №{order_id} доставлен.")
        elif status == "cancelled":
            add_client(NotificationType.CANCELLED, f"Заказ №{order_id} отменён.")
            if payload.get("old_status") in ("assigned", "picked_up", "in_transit"):
                add_courier(
                    NotificationType.CANCELLED,
                    f"Заказ №{order_id} отменён.",
                )

    return out


def _eta(payload: dict[str, Any]) -> list[Planned]:
    client_id = payload.get("client_id")
    if client_id is None or not payload.get("new_eta"):
        return []
    text = (
        f"Заказ №{payload['order_id']}: время доставки изменилось, "
        f"ориентировочно в {_fmt_time(payload['new_eta'])}."
    )
    return [
        Planned(
            user_id=int(client_id),
            order_id=int(payload["order_id"]),
            type=NotificationType.ETA_CHANGED.value,
            text=_short(text),
        )
    ]
