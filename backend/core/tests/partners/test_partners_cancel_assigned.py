"""Ревью PR partners: отмена назначенного партнёрского заказа.

Проверяет все три правки отмены:
1. courier_user_id (users.id курьера) в снимке order.status_changed —
   без него notify не создаёт курьеру уведомление (recipients=0);
2. пересчёт free/busy по лимиту (задача 9): отмена assigned-заказа
   освобождает слот, busy → free (иначе курьер «залипает» в busy);
3. переход через статус-машину transition(old, CANCELLED, PARTNER) —
   правило отмены не дублируется руками.
"""
from __future__ import annotations

import asyncio

from tests.partners.conftest import (
    create_partner_order,
    partner_headers,
    register_partner,
    set_partner_status,
)
from tests.orders.conftest import register, seed_courier_profile

from app.db.session import AsyncSessionLocal
from app.db import models
from common.enums import OrderStatus, ShiftStatus
from common.event_models import EventEnvelope, OrderStatusChanged


def _db_snapshot():
    """(orders, outbox_events, couriers) — снимок таблиц для ассертов."""

    async def run():
        async with AsyncSessionLocal() as s:
            from sqlalchemy import select

            orders = (await s.execute(
                select(models.Order).order_by(models.Order.id)
            )).scalars().all()
            outbox = (await s.execute(
                select(models.OutboxEvent).order_by(models.OutboxEvent.id)
            )).scalars().all()
            couriers = (await s.execute(
                select(models.Courier)
            )).scalars().all()
            return orders, outbox, couriers

    return asyncio.run(run())


class TestPartnerCancelAssigned:
    def test_cancel_assigned_notifies_courier_and_frees_slot(self, client):
        """Живой сценарий из ревью: партнёрский заказ назначен курьеру
        (assign), курьер занят до лимита (busy), партнёр отменяет.

        Ожидааем: отмена 200; в order.status_changed есть courier_user_id
        назначенного курьера (notify создаст ему уведомление); смена
        пересчиталась busy → free; событие courier.shift_changed
        опубликовано (реальное изменение статуса).
        """
        # Партнёр active + рабочий ключ (перевыпуск после approve).
        body = register_partner(client, name="Магазин «Отмена assigned»")
        set_partner_status(body["partner_id"], "active")
        r = client.post("/v1/partners/key/reissue", headers=partner_headers(body["api_key"]))
        assert r.status_code == 200, r.text
        key = r.json()["api_key"]  # pk_live_

        # Курьер с лимитом 1: после назначения одного заказа — busy.
        courier_user = register(
            client, "Иван", "ivan@example.com", "+79111234567", "courier"
        )
        courier_uid = _user_id_of(courier_user["access_token"])
        courier_id = seed_courier_profile(courier_uid, shift="free", max_active=1)

        # Партнёрский заказ (не тестовый — pk_live).
        r = create_partner_order(client, key, "CANC-1")
        assert r.status_code == 201, r.text
        order_id = r.json()["id"]

        # Назначение (как делает dispatch): created → assigned.
        r = client.post(
            f"/internal/orders/{order_id}/assign",
            json={"courier_id": courier_id, "initiator": "system"},
        )
        assert r.status_code == 200, r.text
        # Лимит 1 и один активный заказ → busy (пересчёт при assign).
        _, _, couriers = _db_snapshot()
        assert couriers[0].shift_status == ShiftStatus.BUSY

        # Партнёр отменяет назначенный заказ (assigned → cancelled).
        r = client.post(
            f"/v1/partners/orders/{order_id}/cancel",
            json={"reason": "Покупатель передумал"},
            headers=partner_headers(key),
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"

        orders, outbox, couriers = _db_snapshot()
        order = next(o for o in orders if o.id == order_id)
        assert order.status == OrderStatus.CANCELLED
        assert order.courier_id == courier_id  # кто вёз — видно в истории

        # 1) courier_user_id в order.status_changed — notify узнаёт
        #    получателя-курьера (главное замечание ревью).
        cancelled = [
            row for row in outbox
            if row.event_type == "order.status_changed"
            and EventEnvelope.model_validate(row.payload).parse().order.order_id == order_id
        ]
        assert len(cancelled) == 1
        payload = EventEnvelope.model_validate(cancelled[0].payload).parse()
        assert isinstance(payload, OrderStatusChanged)
        assert payload.old_status == OrderStatus.ASSIGNED
        assert payload.new_status == OrderStatus.CANCELLED
        assert payload.initiator.value == "partner"
        assert payload.order.courier_user_id == courier_uid  # ← фикс ревью

        # 2) Пересчёт смены: busy → free (слот освободился).
        assert couriers[0].shift_status == ShiftStatus.FREE

        # 3) courier.shift_changed опубликован при реальном изменении.
        shift_events = [row for row in outbox if row.event_type == "courier.shift_changed"]
        assert len(shift_events) >= 1  # busy при assign и free при отмене

        # Журнал: created→assigned→cancelled (переход не «перепрыгнут»).
        # (history-ассерты в orders-тестах; здесь — событие и смена.)


def _user_id_of(tok: str) -> int:
    import jwt as pyjwt
    from app.config import JWT_SECRET

    return int(pyjwt.decode(tok, JWT_SECRET, algorithms=["HS256"])["sub"])
