import pytest

from common.geo import (
    BBox,
    fallback_eta_minutes,
    haversine_km,
    is_in_service_area,
    parse_bbox,
    service_area_bbox,
)


def test_spb_moscow_distance():
    assert 620 < haversine_km(59.9343, 30.3351, 55.7558, 37.6173) < 650


def test_zero_distance():
    assert haversine_km(60.0, 30.0, 60.0, 30.0) == 0


def test_fallback_eta_min_one_minute():
    assert fallback_eta_minutes(0.0) == 1


class TestParseBBox:
    def test_parse_valid(self):
        bbox = parse_bbox("27.5,58.4~36.0,61.8")

        assert bbox == BBox(lon_min=27.5, lat_min=58.4, lon_max=36.0, lat_max=61.8)
        assert bbox.as_yandex() == "27.5,58.4~36.0,61.8"

    def test_parse_normalizes_corner_order(self):
        bbox = parse_bbox("36.0,61.8~27.5,58.4")

        assert bbox == BBox(lon_min=27.5, lat_min=58.4, lon_max=36.0, lat_max=61.8)

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "27.5,58.4",
            "27.5,58.4~36.0",
            "a,b~c,d",
            "27.5,58.4~36.0,61.8~40,70",
            "27.5,58.4~36.0,58.4",  # нулевая высота
            "27.5,58.4~27.5,61.8",  # нулевая ширина
            "200,58.4~36.0,61.8",   # долгота вне диапазона
            "27.5,100~36.0,61.8",   # широта вне диапазона
        ],
    )
    def test_parse_invalid(self, value):
        with pytest.raises(ValueError):
            parse_bbox(value)

    def test_contains_inclusive_boundaries(self):
        bbox = parse_bbox("27.5,58.4~36.0,61.8")

        assert bbox.contains(59.93, 30.33)
        assert bbox.contains(58.4, 27.5)
        assert bbox.contains(61.8, 36.0)
        assert not bbox.contains(45.39, -73.96)  # Монреаль
        assert not bbox.contains(59.93, 36.01)
        assert not bbox.contains(61.81, 30.33)

    def test_service_area_bbox_default(self):
        bbox = service_area_bbox()

        assert bbox.contains(59.93, 30.33)
        assert not bbox.contains(45.39, -73.96)

    def test_is_in_service_area_accepts_explicit_bbox(self):
        bbox = parse_bbox("30.0,59.0~31.0,60.0")

        assert is_in_service_area(59.5, 30.5, bbox)
        assert not is_in_service_area(59.5, 31.5, bbox)
