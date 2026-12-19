"""Поиск заказов (номер/телефон/адрес) и история статусов (задача 13):
все три вида поиска, пагинация, is_test в поиске, 401/403/404."""
import pytest

from tests.admin.conftest import (
    bearer,
    register,
    seed_courier_profile,
    seed_history,
    seed_order,
    user_id_of,
)


@pytest.fixture()
def search_env(client):
    """Админ, клиент, курьер; заказы с разными телефонами/адресами."""
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    client_user = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    courier = register(client, "Иван", "ivan@example.com", "+79117770003", "courier")
    client_uid = user_id_of(client_user["access_token"])
    profile = seed_courier_profile(user_id_of(courier["access_token"]))

    o1 = seed_order(client_id=client_uid, status="in_transit", courier_id=profile)
    o2 = seed_order(
        client_id=client_uid, status="created",
        recipient={"name": "Пётр Петров", "phone": "+79119876543"},
        dropoff={"text": "Малая Морская, д. 5", "lat": 59.93, "lon": 30.31},
    )
    o3 = seed_order(
        client_id=client_uid, status="delivered",
        pickup={"text": "Обводный канал, д. 74", "lat": 59.91, "lon": 30.32},
    )
    o_test = seed_order(client_id=client_uid, status="created", is_test=True)
    # o1: заявка в базе — история для карточки админа.
    seed_history(o1, "created", initiator="client", initiator_id=client_uid)
    seed_history(o1, "assigned", from_status="created", initiator="system")
    seed_history(o1, "in_transit", from_status="assigned", initiator="courier",
                 reason="Выехал")

    return {
        "admin": admin, "client": client_user, "courier": courier,
        "o1": o1, "o2": o2, "o3": o3, "o_test": o_test, "profile": profile,
    }


class TestSearch:

    def test_search_by_number(self, client, search_env):
        """Номер входит в OR-условие: цифры номера совпадают и с телефонами,
        поэтому честный ассерт — заказ находится (а не «единственный»)."""
        r = client.get(f"/v1/admin/orders?q={search_env['o1']}",
                       headers=bearer(search_env["admin"]["access_token"]))
        assert r.status_code == 200
        ids = [it["id"] for it in r.json()["items"]]
        assert search_env["o1"] in ids

    def test_search_by_recipient_phone(self, client, search_env):
        r = client.get("/v1/admin/orders?q=9876543",
                       headers=bearer(search_env["admin"]["access_token"]))
        ids = [it["id"] for it in r.json()["items"]]
        assert ids == [search_env["o2"]]

    def test_search_by_client_phone(self, client, search_env):
        r = client.get("/v1/admin/orders?q=7770001",
                       headers=bearer(search_env["admin"]["access_token"]))
        body = r.json()
        ids = {it["id"] for it in body["items"]}
        assert {search_env["o1"], search_env["o2"], search_env["o3"]} <= ids

    def test_search_by_address(self, client, search_env):
        r = client.get("/v1/admin/orders?q=Малая Морская",
                       headers=bearer(search_env["admin"]["access_token"]))
        ids = [it["id"] for it in r.json()["items"]]
        assert ids == [search_env["o2"]]

    def test_search_finds_test_orders(self, client, search_env):
        """Поиск — операционный инструмент: тестовые тоже находит (не отчёт)."""
        r = client.get(f"/v1/admin/orders?q={search_env['o_test']}",
                       headers=bearer(search_env["admin"]["access_token"]))
        ids = [it["id"] for it in r.json()["items"]]
        assert search_env["o_test"] in ids

    def test_search_with_status_filter(self, client, search_env):
        r = client.get("/v1/admin/orders?status=created",
                       headers=bearer(search_env["admin"]["access_token"]))
        ids = {it["id"] for it in r.json()["items"]}
        assert search_env["o2"] in ids
        assert search_env["o1"] not in ids  # in_transit отфильтрован

    def test_search_nothing_found(self, client, search_env):
        r = client.get("/v1/admin/orders?q=несуществующий-адрес-12345",
                       headers=bearer(search_env["admin"]["access_token"]))
        body = r.json()
        assert body["items"] == []
        assert body["total"] == 0

    def test_pagination(self, client, search_env):
        r = client.get("/v1/admin/orders?page=1&page_size=2",
                       headers=bearer(search_env["admin"]["access_token"]))
        body = r.json()
        assert len(body["items"]) == 2
        assert body["total"] == 4
        assert body["page"] == 1 and body["page_size"] == 2

    def test_roles(self, client, search_env):
        assert client.get("/v1/admin/orders").status_code == 401
        r = client.get("/v1/admin/orders?q=123",
                       headers=bearer(search_env["client"]["access_token"]))
        assert r.status_code == 403
        r2 = client.get("/v1/admin/orders?q=123",
                        headers=bearer(search_env["courier"]["access_token"]))
        assert r2.status_code == 403

    def test_item_shape(self, client, search_env):
        r = client.get(f"/v1/admin/orders?q={search_env['o1']}",
                       headers=bearer(search_env["admin"]["access_token"]))
        item = next(it for it in r.json()["items"] if it["id"] == search_env["o1"])
        assert item["recipient_name"] == "Анна Петрова"
        assert item["dropoff_text"] == "Невский пр., д. 28"
        assert item["courier_id"] == search_env["profile"]
        assert item["price_rub"] > 0
        assert item["status"] == "in_transit"


class TestHistory:

    def test_history_full_timeline(self, client, search_env):
        r = client.get(f"/v1/admin/orders/{search_env['o1']}/history",
                       headers=bearer(search_env["admin"]["access_token"]))
        assert r.status_code == 200
        body = r.json()
        assert body["order_id"] == search_env["o1"]
        assert body["total"] == 3
        # Хронология: created → assigned → in_transit, инициаторы на месте.
        assert [(it["from_status"], it["to_status"], it["initiator"])
                for it in body["items"]] == [
            (None, "created", "client"),
            ("created", "assigned", "system"),
            ("assigned", "in_transit", "courier"),
        ]
        assert body["items"][2]["reason"] == "Выехал"

    def test_history_missing_order_404(self, client, search_env):
        r = client.get("/v1/admin/orders/99999/history",
                       headers=bearer(search_env["admin"]["access_token"]))
        assert r.status_code == 404

    def test_history_roles(self, client, search_env):
        assert client.get(
            f"/v1/admin/orders/{search_env['o1']}/history").status_code == 401
        r = client.get(f"/v1/admin/orders/{search_env['o1']}/history",
                       headers=bearer(search_env["client"]["access_token"]))
        assert r.status_code == 403
