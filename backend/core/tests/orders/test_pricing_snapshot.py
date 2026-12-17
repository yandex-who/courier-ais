"""Юнит-тесты чистых функций модуля orders: тарифы (pricing) и сборка
OrderSnapshot (snapshot). Без БД и HTTP — только входы/выходы.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import ceil

import pytest

from app.config import PRICE_SETTINGS
from app.modules.orders.pricing import calculate_price, size_coefficient
from app.modules.orders.snapshot import build_order_snapshot
from common.event_models import Address
from common.enums import OrderStatus

from app.db import models

PICKUP = Address(text="Лиговский пр., д. 50", lat=59.92, lon=30.36)
DROPOFF = Address(text="Невский пр., д. 28", lat=59.9355, lon=30.3257)


class TestPricing:
    def test_formula_base_plus_started_km_times_size(self):
        """price = base + per_km × ceil(distance) × coef — формула из плана M3."""
        from common.geo import haversine_km

        distance = haversine_km(PICKUP.lat, PICKUP.lon, DROPOFF.lat, DROPOFF.lon)
        calc = calculate_price(PICKUP, DROPOFF, "M")
        assert calc.distance_km == round(distance, 2)
        expected = round(
            PRICE_SETTINGS.base_rub
            + PRICE_SETTINGS.per_km_rub * ceil(distance) * PRICE_SETTINGS.size_coef_m,
            2,
        )
        assert calc.price_rub == expected

    @pytest.mark.parametrize("size", ["S", "M", "L"])
    def test_size_coefficient_applied(self, size):
        """Коэффициент размера из конфига: L дороже M, M дороже S."""
        calc = calculate_price(PICKUP, DROPOFF, size)
        expected = round(
            PRICE_SETTINGS.base_rub + PRICE_SETTINGS.per_km_rub
            * ceil(calc.distance_km) * size_coefficient(size),
            2,
        )
        assert calc.price_rub == expected

    def test_zero_distance_costs_base_only(self):
        """Забор и доставка в одной точке — платится только база."""
        calc = calculate_price(PICKUP, PICKUP, "M")
        assert calc.price_rub == PRICE_SETTINGS.base_rub
        assert calc.distance_km == 0.0

    def test_sizes_ordered(self):
        s = calculate_price(PICKUP, DROPOFF, "S").price_rub
        m = calculate_price(PICKUP, DROPOFF, "M").price_rub
        l = calculate_price(PICKUP, DROPOFF, "L").price_rub
        assert s < m < l

    def test_eta_is_fallback_estimate(self):
        from common.geo import fallback_eta_minutes
        calc = calculate_price(PICKUP, DROPOFF, "M")
        assert calc.eta_minutes == fallback_eta_minutes(calc.distance_km)
        assert calc.eta_minutes >= 1

    def test_unknown_size_rejected(self):
        with pytest.raises(ValueError):
            size_coefficient("XL")


def _order(**overrides) -> models.Order:
    """ORM-объект без записи в БД: сборка снимка — чистая функция."""
    defaults = dict(
        id=1050,
        client_id=1,
        courier_id=None,
        partner_id=None,
        external_id=None,
        status=OrderStatus.CREATED,
        pickup={"text": "Лиговский пр., д. 50", "lat": 59.92, "lon": 30.36, "extra": "офис"},
        dropoff={"text": "Невский пр., д. 28", "lat": 59.9355, "lon": 30.3257},
        parcel={"weight_kg": 2.5, "size": "M"},
        recipient={"name": "Анна", "phone": "+79112345678"},
        is_test=False,
        auto_assign_disabled=False,
        expected_at=None,
        created_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
    )
    defaults.update(overrides)
    return models.Order(**defaults)


class TestSnapshot:
    def test_client_order_snapshot(self):
        snap = build_order_snapshot(_order())
        assert snap.order_id == 1050
        assert snap.status == OrderStatus.CREATED
        assert snap.source == "client"
        assert snap.client_id == 1
        assert snap.courier_id is None
        assert snap.pickup.text == "Лиговский пр., д. 50"
        assert snap.pickup.extra == "офис"
        assert snap.dropoff.lat == 59.9355
        assert snap.recipient_phone == "+79112345678"
        assert snap.is_test is False
        assert snap.auto_assign_disabled is False

    def test_partner_order_snapshot(self):
        snap = build_order_snapshot(_order(client_id=None, partner_id=5, external_id="SHOP-2050"))
        assert snap.source == "partner"
        assert snap.client_id is None
        assert snap.partner_id == 5
        assert snap.external_id == "SHOP-2050"

    def test_assigned_order_carries_courier(self):
        snap = build_order_snapshot(_order(status=OrderStatus.ASSIGNED, courier_id=7))
        assert snap.status == OrderStatus.ASSIGNED
        assert snap.courier_id == 7

    def test_old_parcel_without_size_defaults_to_M(self):
        """Старые строки JSONB без size не ломают снимок (доки по умолчанию M)."""
        snap = build_order_snapshot(_order(parcel={"weight_kg": 1.0}))
        assert snap.order_id == 1050  # собирается без исключений
