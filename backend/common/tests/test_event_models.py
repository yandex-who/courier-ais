"""Юнит-тесты common.event_models: контракт Address (pickup/dropoff)."""
import pytest

from common.event_models import Address


class TestAddressValid:
    def test_minimal(self):
        a = Address(text="Лиговский пр., д. 50", lat=59.92, lon=30.36)
        assert a.text == "Лиговский пр., д. 50"
        assert a.extra is None

    def test_with_extra(self):
        a = Address(
            text="Невский пр., д. 1",
            lat=59.9355,
            lon=30.3257,
            extra="подъезд 3, этаж 4",
        )
        assert a.extra == "подъезд 3, этаж 4"

    def test_coordinate_bounds(self):
        Address(lat=-90, lon=-180, text="Юго-западный угол")
        Address(lat=90, lon=180, text="Северо-восточный угол")


class TestAddressInvalid:
    def test_lat_out_of_range(self):
        with pytest.raises(ValueError):
            Address(text="x", lat=90.001, lon=0)

    def test_lon_out_of_range(self):
        with pytest.raises(ValueError):
            Address(text="x", lat=0, lon=180.001)

    def test_missing_text(self):
        with pytest.raises(ValueError):
            Address(lat=0, lon=0)


class TestAddressSerialization:
    def test_json_roundtrip(self):
        a = Address(text="Лиговский пр., д. 50", lat=59.92, lon=30.36, extra="домофон 50К")
        data = a.model_dump(mode="json")
        assert data == {
            "text": "Лиговский пр., д. 50",
            "lat": 59.92,
            "lon": 30.36,
            "extra": "домофон 50К",
        }
        assert Address.model_validate(data) == a
