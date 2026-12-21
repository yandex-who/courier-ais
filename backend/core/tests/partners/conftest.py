"""Общие хелперы тестов модуля partners (файлы test_partners_*).

Регистрация партнёра — через живой API (ключ настоящий, в БД — хэш),
заказы — через /v1/partners/orders с X-API-Key. Геокодер подменяется
FakeGeocoder'ом (как в tests/orders), сеть не нужна.
"""
from __future__ import annotations

import asyncio

import pytest

PICKUP = {"text": "Лиговский пр., д. 50", "lat": 59.92, "lon": 30.36}
DROPOFF = {"text": "Невский пр., д. 28", "lat": 59.9355, "lon": 30.3257}
PARCEL = {"weight_kg": 2.5, "size": "M"}
RECIPIENT = {"name": "Анна Петрова", "phone": "+79112345678"}


def partner_headers(raw_key: str) -> dict:
    return {"X-API-Key": raw_key}


def register_partner(client, name="Магазин «Ромашка»", webhook_url=None):
    """POST /v1/partners/register → (json, raw_api_key). Ключ показывается здесь."""
    body = {"name": name}
    if webhook_url:
        body["webhook_url"] = webhook_url
    r = client.post("/v1/partners/register", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def create_partner_order(client, key, external_id, pickup=None, dropoff=None,
                         is_test=None, comment=None):
    """POST /v1/partners/orders c X-API-Key."""
    body = {
        "external_id": external_id,
        "pickup": pickup or PICKUP,
        "dropoff": dropoff or DROPOFF,
        "parcel": PARCEL,
        "recipient": RECIPIENT,
    }
    if is_test is not None:
        body["is_test"] = is_test
    if comment is not None:
        body["comment"] = comment
    return client.post("/v1/partners/orders", json=body, headers=partner_headers(key))


def set_partner_status(partner_id, status):
    """Прямой статус партнёра в БД (как approve/block админом)."""
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            partner = await s.get(models.Partner, partner_id)
            assert partner is not None, "set_partner_status: partner not found"
            partner.status = status
            await s.commit()
            return partner.id

    return asyncio.run(run())


def partner_row(partner_id):
    """Строка партнёра из БД (api_key там — хэш)."""
    from app.db.session import AsyncSessionLocal
    from app.db import models

    async def run():
        async with AsyncSessionLocal() as s:
            return await s.get(models.Partner, partner_id)

    return asyncio.run(run())


class FakeGeocoder:
    """Подмена DispatchGeocoder для партнёрских тестов: без сети."""

    def __init__(self, mapping: dict[str, tuple[float, float]] | None = None) -> None:
        self.mapping = mapping or {}

    async def geocode(self, address: str) -> tuple[float, float]:
        if address not in self.mapping:
            from app.modules.orders.geocoder import GeocodeNotFoundError

            raise GeocodeNotFoundError(address)
        return self.mapping[address]

    async def close(self) -> None:
        pass


@pytest.fixture()
def fake_geocoder_partner(client):
    """Геокодер без сети: известные адреса → координаты, прочие → 422.

    Подменяем FastAPI-зависимость get_geocoder (её инжектит и api-слой
    партнёров, и сервис при создании заказа без координат) — как
    фикстура geocoder в tests/orders/test_geocoding.py.
    """
    from app.main import app
    from app.modules.orders.geocoder import get_geocoder

    fake = FakeGeocoder(
        {
            "Склад Ромашки, СПб": (59.92, 30.36),
            "Невский пр., д. 28": (59.9355, 30.3257),
        }
    )
    app.dependency_overrides[get_geocoder] = lambda: fake
    try:
        yield fake
    finally:
        app.dependency_overrides.pop(get_geocoder, None)


@pytest.fixture(autouse=True)
def _reset_register_throttle():
    """Сброс register-throttle между тестами (ревью PR: лимит глобальный,
    без сброса 11-я регистрация в тест-файле получала бы 429)."""
    from app.modules.partners import api as partners_api

    saved = partners_api.register_rate_limiter
    partners_api.register_rate_limiter = type(saved)()  # свежий счётчик
    yield
    partners_api.register_rate_limiter = saved
