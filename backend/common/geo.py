"""Расчёт по прямой: запасной режим при недоступности Яндекс Карт и подбор ближайшего курьера."""
from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def fallback_eta_minutes(distance_km: float, speed_kmh: float = 25.0, detour_factor: float = 1.3) -> int:
    return max(1, round(distance_km * detour_factor / speed_kmh * 60))
