"""Изменение заказа PATCH (M3, задача 6): до «Забран», после — 409,
пересчёт цены, права (владелец/админ).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.modules.orders.pricing import calculate_price
from common.event_models import Address

from tests.orders.conftest import PICKUP, bearer, register, seed_order, user_id_of

# Дальняя точка: расстояние больше, цена пересчитывается выше.
FAR_DROPOFF = {"text": "Пушкин, ул. Набережная, д. 1", "lat": 59.6250, "lon": 29.5750}


@pytest.fixture()
def seeded(client: TestClient):
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    courier = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    maria_uid = user_id_of(maria["access_token"])
    return {
        "maria": maria, "admin": admin, "courier": courier,
        "editable": seed_order(client_id=maria_uid, status="created"),
        "assigned": seed_order(client_id=maria_uid, status="assigned"),
        "picked": seed_order(client_id=maria_uid, status="picked_up"),
    }


class TestPatchOrder:
    def test_patch_dropoff_and_price_recalculated(self, client, seeded):
        r = client.get(f"/v1/orders/{seeded['editable']}",
                       headers=bearer(seeded["maria"]["access_token"]))
        before = r.json()["price_rub"]

        r = client.patch(
            f"/v1/orders/{seeded['editable']}",
            json={"dropoff": FAR_DROPOFF, "comment": "Новый адрес"},
            headers=bearer(seeded["maria"]["access_token"]),
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["dropoff"]["text"] == FAR_DROPOFF["text"]
        assert body["comment"] == "Новый адрес"

        expected = calculate_price(
            Address.model_validate(PICKUP), Address.model_validate(FAR_DROPOFF), "M"
        )
        assert body["price_rub"] == expected.price_rub
        assert body["price_rub"] != before  # расстояние выросло — цена пересчитана

    def test_patch_assigned_still_allowed(self, client, seeded):
        """До «Забран»: статус assigned менять ещё можно (курьер ещё не забрал)."""
        r = client.patch(
            f"/v1/orders/{seeded['assigned']}",
            json={"recipient": {"name": "Пётр", "phone": "+79119876543"}},
            headers=bearer(seeded["maria"]["access_token"]),
        )
        assert r.status_code == 200
        assert r.json()["recipient"]["name"] == "Пётр"

    def test_patch_after_picked_up_409(self, client, seeded):
        r = client.patch(
            f"/v1/orders/{seeded['picked']}",
            json={"comment": "уже везут"},
            headers=bearer(seeded["maria"]["access_token"]),
        )
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "order_not_editable"
        assert body["current_status"] == "picked_up"

    def test_foreign_order_404(self, client, seeded):
        r = client.patch(
            f"/v1/orders/{seeded['editable']}",
            json={"comment": "чужой"},
            headers=bearer(seeded["courier"]["access_token"]),
        )
        assert r.status_code == 403  # курьер вообще не допущен к PATCH

    def test_admin_can_edit_any(self, client, seeded):
        r = client.patch(
            f"/v1/orders/{seeded['editable']}",
            json={"comment": "правка админом"},
            headers=bearer(seeded["admin"]["access_token"]),
        )
        assert r.status_code == 200

    def test_missing_order_404(self, client, seeded):
        r = client.patch(
            "/v1/orders/999999",
            json={"comment": "нет такого"},
            headers=bearer(seeded["maria"]["access_token"]),
        )
        assert r.status_code == 404

    def test_no_token_401(self, client, seeded):
        r = client.patch(f"/v1/orders/{seeded['editable']}", json={})
        assert r.status_code == 401

    def test_empty_patch_changes_nothing(self, client, seeded):
        """Пустой PATCH (все поля None) — валиден и ничего не меняет."""
        r = client.get(f"/v1/orders/{seeded['editable']}",
                       headers=bearer(seeded["maria"]["access_token"]))
        before = r.json()
        r = client.patch(f"/v1/orders/{seeded['editable']}", json={},
                         headers=bearer(seeded["maria"]["access_token"]))
        assert r.status_code == 200
        after = r.json()
        assert after["dropoff"] == before["dropoff"]
        assert after["recipient"] == before["recipient"]

    def test_patch_does_not_publish_events(self, client, seeded):
        """Контракта order.updated нет — событие не придумываем."""
        from tests.orders.conftest import db_snapshot
        client.patch(f"/v1/orders/{seeded['editable']}",
                     json={"comment": "без события"},
                     headers=bearer(seeded["maria"]["access_token"]))
        _, _, outbox = db_snapshot()
        assert outbox == []


class TestPatchUsesRowLock:
    """Ревью, пункт 4: PATCH читает строку SELECT ... FOR UPDATE (как assign).

    Сценарий «dispatch назначает курьера одновременно с правкой адреса»:
    транзакции сериализуются на строке заказа — PATCH видит уже
    актуальный статус (assigned после назначения), а не прочитанный до
    чужого коммита created. На SQLite FOR UPDATE игнорируется, поэтому
    блокировка проверяется шпионским методом.
    """

    def test_patch_reads_order_for_update(self, client, seeded, monkeypatch):
        from app.modules.orders import repository as orders_repository

        calls: list[int] = []
        original = orders_repository.OrderRepository.get_by_id_for_update

        async def spy(self, order_id: int):
            calls.append(order_id)
            return await original(self, order_id)

        monkeypatch.setattr(
            orders_repository.OrderRepository, "get_by_id_for_update", spy
        )
        r = client.patch(
            f"/v1/orders/{seeded['editable']}",
            json={"comment": "правка под блокировкой"},
            headers=bearer(seeded["maria"]["access_token"]),
        )
        assert r.status_code == 200
        assert calls == [seeded["editable"]]  # читали именно под блокировкой
