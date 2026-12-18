"""Геокодирование адресов при создании/расчёте/изменении заказа (M3 + M8).

Клиент шлёт адрес текстом (`AddressInput.text`); core до записи заказа
получает координаты у геокодера dispatch (`POST /internal/routing/geocode`).
Если координаты уже переданы — используются как есть, геокодер не зовётся.
Ошибка резолва: 422 (не найден) / 503 (недоступен), в БД ничего не пишется.
"""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.modules.orders.geocoder import (
    DispatchGeocoder,
    GeocodeNotFoundError,
    GeocoderUnavailableError,
)
from common.event_models import EventEnvelope, OrderCreated
from tests.orders.conftest import (
    DROPOFF,
    PARCEL,
    PICKUP,
    RECIPIENT,
    bearer,
    db_snapshot,
    register,
    seed_order,
    user_id_of,
)

PICKUP_TEXT = "Невский проспект, 28, Санкт-Петербург"
DROPOFF_TEXT = "Московский проспект, 10, Санкт-Петербург"
PICKUP_COORDS = (59.9358, 30.325875)
DROPOFF_COORDS = (59.924145, 30.318051)


class FakeGeocoder:
    """Подмена DispatchGeocoder для API-тестов: без сети, с журналом вызовов."""

    def __init__(self, mapping: dict[str, tuple[float, float]] | None = None) -> None:
        self.mapping = mapping if mapping is not None else {
            PICKUP_TEXT: PICKUP_COORDS,
            DROPOFF_TEXT: DROPOFF_COORDS,
        }
        self.error: Exception | None = None
        self.calls: list[str] = []

    async def geocode(self, address: str) -> tuple[float, float]:
        self.calls.append(address)
        if self.error is not None:
            raise self.error
        try:
            return self.mapping[address]
        except KeyError:
            raise GeocodeNotFoundError(address) from None


@pytest.fixture()
def geocoder(client: TestClient):
    from app.main import app
    from app.modules.orders.geocoder import get_geocoder

    fake = FakeGeocoder()
    app.dependency_overrides[get_geocoder] = lambda: fake
    try:
        yield fake
    finally:
        app.dependency_overrides.pop(get_geocoder, None)


@pytest.fixture()
def users(client: TestClient):
    maria = register(client, "Мария", "maria@example.com", "+79117770001", "client")
    admin = register(client, "Админ", "admin@example.com", "+79117770002", "admin")
    courier = register(client, "Иван", "ivan@example.com", "+79111234567", "courier")
    return {
        "client": maria,
        "admin": admin,
        "courier": courier,
        "client_id": user_id_of(maria["access_token"]),
    }


def _body(pickup=None, dropoff=None):
    return {
        "pickup": pickup if pickup is not None else {"text": PICKUP_TEXT},
        "dropoff": dropoff if dropoff is not None else {"text": DROPOFF_TEXT},
        "parcel": PARCEL,
        "recipient": RECIPIENT,
    }


def _quote_body(pickup=None, dropoff=None):
    return {
        "pickup": pickup if pickup is not None else {"text": PICKUP_TEXT},
        "dropoff": dropoff if dropoff is not None else {"text": DROPOFF_TEXT},
        "parcel": PARCEL,
    }


class TestCreateOrderGeocoding:
    def test_text_only_addresses_are_geocoded_before_save(self, client, users, geocoder):
        r = client.post(
            "/v1/orders",
            json=_body(),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert (body["pickup"]["lat"], body["pickup"]["lon"]) == PICKUP_COORDS
        assert (body["dropoff"]["lat"], body["dropoff"]["lon"]) == DROPOFF_COORDS
        assert body["pickup"]["text"] == PICKUP_TEXT
        assert geocoder.calls == [PICKUP_TEXT, DROPOFF_TEXT]

        # В БД и в событии outbox — уже координаты, а не только текст.
        orders, history, outbox = db_snapshot()
        assert len(orders) == 1
        assert (orders[0].pickup["lat"], orders[0].pickup["lon"]) == PICKUP_COORDS
        assert (orders[0].dropoff["lat"], orders[0].dropoff["lon"]) == DROPOFF_COORDS
        assert len(history) == 1
        assert len(outbox) == 1
        envelope = EventEnvelope.model_validate(outbox[0].payload)
        payload = envelope.parse()
        assert isinstance(payload, OrderCreated)
        assert (payload.order.pickup.lat, payload.order.pickup.lon) == PICKUP_COORDS
        assert (payload.order.dropoff.lat, payload.order.dropoff.lon) == DROPOFF_COORDS

    def test_given_coordinates_skip_geocoder(self, client, users, geocoder):
        """Обратная совместимость: адрес с lat/lon (карта/старый клиент) — без геокодера."""
        r = client.post(
            "/v1/orders",
            json=_body(pickup=PICKUP, dropoff=DROPOFF),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 201, r.text
        assert geocoder.calls == []
        assert r.json()["pickup"]["lat"] == PICKUP["lat"]

    def test_one_text_one_coordinates_only_geocodes_missing_one(self, client, users, geocoder):
        r = client.post(
            "/v1/orders",
            json=_body(pickup=PICKUP, dropoff={"text": DROPOFF_TEXT}),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 201, r.text
        assert geocoder.calls == [DROPOFF_TEXT]
        assert (r.json()["dropoff"]["lat"], r.json()["dropoff"]["lon"]) == DROPOFF_COORDS

    def test_address_not_found_422_and_nothing_saved(self, client, users, geocoder):
        geocoder.error = GeocodeNotFoundError(DROPOFF_TEXT)
        r = client.post(
            "/v1/orders",
            json=_body(),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 422, r.text
        assert DROPOFF_TEXT in r.json()["detail"]
        orders, history, outbox = db_snapshot()
        assert orders == [] and history == [] and outbox == []

    def test_geocoder_unavailable_503_and_nothing_saved(self, client, users, geocoder):
        geocoder.error = GeocoderUnavailableError("down")
        r = client.post(
            "/v1/orders",
            json=_body(),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 503, r.text
        assert "unavailable" in r.json()["detail"].lower()
        orders, history, outbox = db_snapshot()
        assert orders == [] and history == [] and outbox == []

    def test_lat_without_lon_rejected_422_before_geocoder(self, client, users, geocoder):
        r = client.post(
            "/v1/orders",
            json=_body(pickup={"text": PICKUP_TEXT, "lat": 59.9}),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 422
        assert geocoder.calls == []


class TestQuoteGeocoding:
    def test_text_only_addresses_geocoded(self, client, users, geocoder):
        r = client.post(
            "/v1/orders/quote",
            json=_quote_body(),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 200, r.text
        assert r.json()["price_rub"] > 0
        assert geocoder.calls == [PICKUP_TEXT, DROPOFF_TEXT]

    def test_quote_with_coords_skips_geocoder(self, client, users, geocoder):
        r = client.post(
            "/v1/orders/quote",
            json=_quote_body(pickup=PICKUP, dropoff=DROPOFF),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 200, r.text
        assert geocoder.calls == []

    @pytest.mark.parametrize("error,code", [
        (GeocodeNotFoundError("x"), 422),
        (GeocoderUnavailableError("down"), 503),
    ])
    def test_quote_geocoder_errors(self, client, users, geocoder, error, code):
        geocoder.error = error
        r = client.post(
            "/v1/orders/quote",
            json=_quote_body(),
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == code


class TestPatchGeocoding:
    def test_patch_text_dropoff_geocoded(self, client, users, geocoder):
        order_id = seed_order(client_id=users["client_id"], status="created")
        r = client.patch(
            f"/v1/orders/{order_id}",
            json={"dropoff": {"text": DROPOFF_TEXT}},
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["dropoff"]["text"] == DROPOFF_TEXT
        assert (body["dropoff"]["lat"], body["dropoff"]["lon"]) == DROPOFF_COORDS
        assert geocoder.calls == [DROPOFF_TEXT]

        orders, _, _ = db_snapshot()
        assert (orders[0].dropoff["lat"], orders[0].dropoff["lon"]) == DROPOFF_COORDS

    def test_patch_coords_skip_geocoder(self, client, users, geocoder):
        order_id = seed_order(client_id=users["client_id"], status="created")
        r = client.patch(
            f"/v1/orders/{order_id}",
            json={"dropoff": DROPOFF},
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 200, r.text
        assert geocoder.calls == []

    def test_patch_geocode_error_leaves_order_unchanged(self, client, users, geocoder):
        order_id = seed_order(client_id=users["client_id"], status="created")
        geocoder.error = GeocodeNotFoundError("нет адреса")
        r = client.patch(
            f"/v1/orders/{order_id}",
            json={"dropoff": {"text": "Несуществующий адрес"}},
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 422
        r = client.get(
            f"/v1/orders/{order_id}",
            headers=bearer(users["client"]["access_token"]),
        )
        assert r.status_code == 200
        assert r.json()["dropoff"]["text"] == DROPOFF["text"]


class TestDispatchGeocoderClient:
    """Юнит-тесты HTTP-клиента dispatch /internal/routing/geocode (без сети)."""

    async def test_success_contract(self):
        seen: list[tuple[str, str, dict]] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            seen.append((request.method, str(request.url), json.loads(request.content)))
            return httpx.Response(200, json={
                "found": True, "lat": 59.9358, "lon": 30.325875,
                "source": "yandex", "degraded": False,
            })

        g = DispatchGeocoder(
            base_url="http://dispatch:8000/",
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        try:
            result = await g.geocode(PICKUP_TEXT)
        finally:
            await g.close()
        assert result == PICKUP_COORDS
        assert seen == [
            ("POST", "http://dispatch:8000/internal/routing/geocode", {"address": PICKUP_TEXT})
        ]

    async def test_found_false_is_not_found(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={
                "found": False, "lat": None, "lon": None,
                "source": "unavailable", "degraded": True,
            })

        g = DispatchGeocoder(
            base_url="http://dispatch:8000",
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        try:
            with pytest.raises(GeocodeNotFoundError):
                await g.geocode("Неизвестный адрес")
        finally:
            await g.close()

    @pytest.mark.parametrize("response", [
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"found": True, "lat": None, "lon": None}),
        httpx.Response(200, json={"found": True, "lat": 120.0, "lon": 30.0}),
        httpx.Response(200, text="not json"),
    ])
    async def test_bad_response_is_unavailable(self, response):
        async def handler(request: httpx.Request) -> httpx.Response:
            return response

        g = DispatchGeocoder(
            base_url="http://dispatch:8000",
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        try:
            with pytest.raises(GeocoderUnavailableError):
                await g.geocode("Адрес")
        finally:
            await g.close()

    async def test_network_error_is_unavailable(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

        g = DispatchGeocoder(
            base_url="http://dispatch:8000",
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        try:
            with pytest.raises(GeocoderUnavailableError):
                await g.geocode("Адрес")
        finally:
            await g.close()
