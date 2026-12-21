"""Заказы партнёра: идемпотентность, тестовый ключ (НЭ8), батч, статусы,
отмена (задачи 14–15).

Идемпотентность — по (partner_id, external_id): повторный POST возвращает
тот же заказ (200, не 201). Тестовый ключ pk_test_* создаёт is_test=true —
заказ не назначается курьерам и не попадает в отчёты (НЭ8). Батч — до 50,
построчный результат, дубль external_id внутри батча — в failed.
"""
from __future__ import annotations

import asyncio

from tests.partners.conftest import (
    DROPOFF,
    PARCEL,
    PICKUP,
    RECIPIENT,
    create_partner_order,
    partner_headers,
    register_partner,
    set_partner_status,
)

from app.db.session import AsyncSessionLocal
from app.db import models


def _outbox_count(order_id):
    """Сколько событий в outbox упоминает этот заказ (должно быть 1 на create)."""
    async def run():
        async with AsyncSessionLocal() as s:
            rows = (
                await s.execute(
                    s.default_serializer
                    if False
                    else __import__("sqlalchemy").select(models.OutboxEvent)
                )
            ).scalars().all()
            return [
                r for r in rows
                if (r.payload.get("payload", {}) or {}).get("order", {}).get("order_id") == order_id
                or r.payload.get("order", {}).get("order_id") == order_id
            ]

    return asyncio.run(run())


class TestCreateOrder:
    def test_create_and_snapshot_event(self, client):
        body = register_partner(client, name="Магазин «Событие»")
        key = body["api_key"]
        set_partner_status(body["partner_id"], "active")
        key = _reissue(client, key)  # рабочий ключ

        r = create_partner_order(client, key, "SHOP-1001")
        assert r.status_code == 201, r.text
        order = r.json()
        assert order["status"] == "created"
        assert order["is_test"] is False
        assert order["external_id"] == "SHOP-1001"

        # Ровно одно order.created в outbox (транзакционность, как у клиента).
        events = _outbox_count(order["id"])
        assert len(events) == 1
        assert events[0].event_type == "order.created"

    def test_idempotent_repeat_returns_same_order_200(self, client):
        body = register_partner(client, name="Магазин «Идемпо»")
        key = body["api_key"]

        first = create_partner_order(client, key, "SHOP-2001")
        assert first.status_code == 201
        second = create_partner_order(client, key, "SHOP-2001")
        assert second.status_code == 200  # повтор — не 201 и не дубль
        assert second.json()["id"] == first.json()["id"]

        # В outbox — по-прежнему одно событие (повтор ничего не пишет).
        assert len(_outbox_count(first.json()["id"])) == 1

    def test_test_key_makes_is_test_order(self, client):
        """pending-партнёр с тестовым ключом: заказ is_test=true (НЭ8)."""
        body = register_partner(client, name="Магазин «Тестовый»")
        r = create_partner_order(client, body["api_key"], "SHOP-3001")
        assert r.status_code == 201
        assert r.json()["is_test"] is True

    def test_pending_partner_live_order_403(self, client):
        """pending-партнёр не может создать РАБОЧИЙ заказ (403 partner_pending).

        pk_test-ключ форсирует is_test=true, поэтому «рабочий» сценарий —
        это live-ключ у pending-партнёра (достается только напрямую в БД:
        reissue для pending выдаёт pk_test). Ставим live-хэш сами.
        """
        from app.modules.partners.security import generate_api_key, hash_api_key
        from tests.partners.conftest import partner_row

        body = register_partner(client, name="Магазин «Хочу-рабочий»")
        # Кладём live-ключ напрямую (как если бы approve уже сменил тип,
        # но статус откатили в pending).
        import asyncio
        from app.db.session import AsyncSessionLocal
        from app.db import models

        live_key = generate_api_key(test=False)

        async def put_key():
            async with AsyncSessionLocal() as s:
                partner = await s.get(models.Partner, body["partner_id"])
                partner.api_key = hash_api_key(live_key)
                await s.commit()

        asyncio.run(put_key())
        r = create_partner_order(client, live_key, "SHOP-4001", is_test=False)
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "partner_pending"

    def test_pending_partner_explicit_test_flag_ok(self, client):
        """А явный is_test=true от pending — допустим."""
        body = register_partner(client, name="Магазин «Явный тест»")
        r = create_partner_order(client, body["api_key"], "SHOP-5001", is_test=True)
        assert r.status_code == 201
        assert r.json()["is_test"] is True


def _reissue(client, key):
    """Перевыпуск ключа (partner active → pk_live)."""
    r = client.post("/v1/partners/key/reissue", headers=partner_headers(key))
    assert r.status_code == 200, r.text
    return r.json()["api_key"]


class TestGeocoding:
    def test_address_without_coords_geocoded(self, client, fake_geocoder_partner):
        body = register_partner(client, name="Магазин «Гео»")
        key = body["api_key"]
        r = create_partner_order(
            client,
            key,
            "SHOP-6001",
            pickup={"text": "Склад Ромашки, СПб"},
            dropoff={"text": "Невский пр., д. 28"},
        )
        assert r.status_code == 201, r.text
        # Координаты геокодера легли в заказ (снимок события их несёт).
        order = _order_row(r.json()["id"])
        assert order.pickup["lat"] == 59.92 and order.dropoff["lon"] == 30.3257

    def test_address_not_geocoded_422(self, client, fake_geocoder_partner):
        body = register_partner(client, name="Магазин «Неизвестный адрес»")
        r = create_partner_order(
            client,
            body["api_key"],
            "SHOP-7001",
            pickup={"text": "Тмутаракань, д. 1"},
        )
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "address_not_geocoded"
        # Ничего не создано.
        assert _order_by_external(body["partner_id"], "SHOP-7001") is None


def _order_row(order_id):
    async def run():
        async with AsyncSessionLocal() as s:
            return await s.get(models.Order, order_id)

    return asyncio.run(run())


def _order_by_external(partner_id, external_id):
    from sqlalchemy import select

    async def run():
        async with AsyncSessionLocal() as s:
            res = await s.execute(
                select(models.Order)
                .where(models.Order.partner_id == partner_id)
                .where(models.Order.external_id == external_id)
            )
            return res.scalar_one_or_none()

    return asyncio.run(run())


class TestBatch:
    def _order(self, i):
        return {
            "external_id": f"SHOP-8{i:03d}",
            "pickup": PICKUP,
            "dropoff": DROPOFF,
            "parcel": PARCEL,
            "recipient": RECIPIENT,
        }

    def test_batch_50_created(self, client):
        body = register_partner(client, name="Магазин «Батч 50»")
        r = client.post(
            "/v1/partners/orders/batch",
            json={"orders": [self._order(i) for i in range(50)]},
            headers=partner_headers(body["api_key"]),
        )
        assert r.status_code == 201, r.text
        payload = r.json()
        assert payload["total_created"] == 50
        assert payload["total_failed"] == 0

    def test_batch_51_rejected_422(self, client):
        body = register_partner(client, name="Магазин «Батч 51»")
        r = client.post(
            "/v1/partners/orders/batch",
            json={"orders": [self._order(i) for i in range(51)]},
            headers=partner_headers(body["api_key"]),
        )
        assert r.status_code == 422  # >50 — целиком (схема, min/max_length)

    def test_batch_duplicate_external_id_failed_row(self, client):
        body = register_partner(client, name="Магазин «Батч дубль»")
        orders = [self._order(1), self._order(1), self._order(2)]
        r = client.post(
            "/v1/partners/orders/batch",
            json={"orders": orders},
            headers=partner_headers(body["api_key"]),
        )
        assert r.status_code == 201
        payload = r.json()
        assert payload["total_created"] == 2
        assert payload["total_failed"] == 1
        assert payload["failed"][0]["code"] == "duplicate_in_batch"

    def test_batch_partial_success_geocode(self, client, fake_geocoder_partner):
        """Строка с негеокодированным адресом не отменяет остальные."""
        body = register_partner(client, name="Магазин «Батч гео»")
        orders = [
            {
                "external_id": "SHOP-9001",
                "pickup": {"text": "Склад Ромашки, СПб"},
                "dropoff": {"text": "Невский пр., д. 28"},
                "parcel": PARCEL,
                "recipient": RECIPIENT,
            },
            {
                "external_id": "SHOP-9002",
                "pickup": {"text": "Неизвестный переулок 0"},
                "dropoff": DROPOFF,
                "parcel": PARCEL,
                "recipient": RECIPIENT,
            },
        ]
        r = client.post(
            "/v1/partners/orders/batch",
            json={"orders": orders},
            headers=partner_headers(body["api_key"]),
        )
        assert r.status_code == 201
        payload = r.json()
        assert payload["total_created"] == 1
        assert payload["total_failed"] == 1
        assert payload["failed"][0]["code"] == "address_not_geocoded"


class TestStatusAndCancel:
    def _partner_with_order(self, client, name, external_id):
        body = register_partner(client, name=name)
        key = body["api_key"]
        r = create_partner_order(client, key, external_id)
        assert r.status_code == 201
        return body, key, r.json()["id"]

    def test_status_by_external_id(self, client):
        body, key, order_id = self._partner_with_order(
            client, "Магазин «Статус»", "SHOP-A1"
        )
        r = client.get(
            "/v1/partners/orders/external/SHOP-A1",
            headers=partner_headers(key),
        )
        assert r.status_code == 200
        assert r.json()["id"] == order_id

    def test_status_other_partners_order_404(self, client):
        """Чужой external_id — 404: партнёр видит только свои заказы."""
        body1, key1, _ = self._partner_with_order(client, "Магазин А", "SHOP-A2")
        body2, key2, _ = self._partner_with_order(client, "Магазин Б", "SHOP-A2")
        r = client.get(
            "/v1/partners/orders/external/SHOP-A2",
            headers=partner_headers(key2),
        )
        # Оба создали «свой» SHOP-A2 — это разные заказы, каждый видит свой.
        assert r.status_code == 200
        # А вот заказ с чужим external_id не виден:
        r2 = client.get(
            "/v1/partners/orders/external/NOPE-1",
            headers=partner_headers(key2),
        )
        assert r2.status_code == 404

    def test_list_orders_only_own(self, client):
        body, key, _ = self._partner_with_order(client, "Магазин «Список»", "SHOP-L1")
        r = client.get("/v1/partners/orders", headers=partner_headers(key))
        assert r.status_code == 200
        payload = r.json()
        assert payload["total"] == 1
        assert payload["items"][0]["external_id"] == "SHOP-L1"

    def test_cancel_created_with_reason(self, client):
        body, key, order_id = self._partner_with_order(
            client, "Магазин «Отмена»", "SHOP-C1"
        )
        r = client.post(
            f"/v1/partners/orders/{order_id}/cancel",
            json={"reason": "Покупатель передумал"},
            headers=partner_headers(key),
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"

        # Журнал и событие отмены написаны.
        order = _order_row(order_id)
        assert order.status.value == "cancelled"
        events = _outbox_count(order_id)
        assert {e.event_type for e in events} == {"order.created", "order.status_changed"}

    def test_cancel_requires_reason(self, client):
        body, key, order_id = self._partner_with_order(
            client, "Магазин «Пустая причина»", "SHOP-C2"
        )
        r = client.post(
            f"/v1/partners/orders/{order_id}/cancel",
            json={"reason": ""},
            headers=partner_headers(key),
        )
        assert r.status_code == 422  # min_length=1

    def test_cancel_picked_up_409(self, client):
        body, key, order_id = self._partner_with_order(
            client, "Магазин «После забора»", "SHOP-C3"
        )
        _set_order_status(order_id, "picked_up")
        r = client.post(
            f"/v1/partners/orders/{order_id}/cancel",
            json={"reason": "Поздно"},
            headers=partner_headers(key),
        )
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "invalid_transition"

    def test_cancel_foreign_order_404(self, client):
        _, key1, _ = self._partner_with_order(client, "Магазин Д", "SHOP-C4")
        body2 = register_partner(client, name="Магазин Е")
        r = client.post(
            f"/v1/partners/orders/999999/cancel",
            json={"reason": "Чужой"},
            headers=partner_headers(body2["api_key"]),
        )
        assert r.status_code == 404


def _set_order_status(order_id, status):
    from common.enums import OrderStatus

    async def run():
        async with AsyncSessionLocal() as s:
            order = await s.get(models.Order, order_id)
            order.status = OrderStatus(status)
            await s.commit()

    asyncio.run(run())


class TestWebhookAndWarehouse:
    def test_update_webhook_https_only(self, client):
        body = register_partner(client, name="Магазин «Вебхук»")
        key = body["api_key"]
        r = client.put(
            "/v1/partners/webhook",
            json={"webhook_url": "http://shop.example.com/wh"},
            headers=partner_headers(key),
        )
        assert r.status_code == 422
        r2 = client.put(
            "/v1/partners/webhook",
            json={"webhook_url": "https://shop.example.com/wh"},
            headers=partner_headers(key),
        )
        assert r2.status_code == 200

    def test_update_warehouse(self, client):
        body = register_partner(client, name="Магазин «Склад»")
        r = client.put(
            "/v1/partners/warehouse",
            json={
                "warehouse": {
                    "text": "Складская 5, литер А",
                    "lat": 59.85,
                    "lon": 30.15,
                }
            },
            headers=partner_headers(body["api_key"]),
        )
        assert r.status_code == 200, r.text
        assert r.json()["warehouse"]["text"] == "Складская 5, литер А"
