from dataclasses import dataclass
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt

from common.config import SERVICE_AREA_BBOX

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def fallback_eta_minutes(distance_km: float, speed_kmh: float = 25.0, detour_factor: float = 1.3) -> int:
    return max(1, round(distance_km * detour_factor / speed_kmh * 60))


@dataclass(frozen=True, slots=True)
class BBox:
    lon_min: float
    lat_min: float
    lon_max: float
    lat_max: float

    def contains(self, lat: float, lon: float) -> bool:
        return (
            self.lat_min <= lat <= self.lat_max
            and self.lon_min <= lon <= self.lon_max
        )

    def as_yandex(self) -> str:
        return f"{self.lon_min},{self.lat_min}~{self.lon_max},{self.lat_max}"


def parse_bbox(value: str) -> BBox:
    try:
        left, right = value.split("~")
        lon1, lat1 = (float(part) for part in left.split(","))
        lon2, lat2 = (float(part) for part in right.split(","))
    except (AttributeError, ValueError) as exc:
        raise ValueError(
            f"invalid bbox {value!r}, expected 'lon1,lat1~lon2,lat2'"
        ) from exc

    for lon in (lon1, lon2):
        if not -180.0 <= lon <= 180.0:
            raise ValueError(f"bbox longitude out of range: {lon}")
    for lat in (lat1, lat2):
        if not -90.0 <= lat <= 90.0:
            raise ValueError(f"bbox latitude out of range: {lat}")

    if lon1 == lon2 or lat1 == lat2:
        raise ValueError(f"bbox {value!r} must have non-zero width and height")

    return BBox(
        lon_min=min(lon1, lon2),
        lat_min=min(lat1, lat2),
        lon_max=max(lon1, lon2),
        lat_max=max(lat1, lat2),
    )


@lru_cache(maxsize=1)
def service_area_bbox() -> BBox:
    return parse_bbox(SERVICE_AREA_BBOX)


def is_in_service_area(lat: float, lon: float, bbox: BBox | None = None) -> bool:
    return (bbox or service_area_bbox()).contains(lat, lon)
