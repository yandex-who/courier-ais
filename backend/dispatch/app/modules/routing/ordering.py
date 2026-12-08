from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from common.geo import haversine_km


def nearest_neighbor_route(courier_lat: float, courier_lon: float, points: Sequence[Any]) -> tuple[list[Any], float]:
    if not points:
        return [], 0.0

    remaining = list(points)
    pending_pickups = {p.order_id for p in remaining if p.stop_type == "pickup"}
    ordered: list[Any] = []
    lat, lon = courier_lat, courier_lon
    total_km = 0.0

    while remaining:
        available = [
            i for i, p in enumerate(remaining)
            if p.stop_type == "pickup" or p.order_id not in pending_pickups
        ]
        # В available всегда есть хотя бы один pickup, пока есть незавершённые заборы, поэтому список не пуст
        nearest_idx = min(available, key=lambda i: haversine_km(lat, lon, remaining[i].lat, remaining[i].lon))
        stop = remaining.pop(nearest_idx)
        total_km += haversine_km(lat, lon, stop.lat, stop.lon)
        ordered.append(stop)
        if stop.stop_type == "pickup":
            pending_pickups.discard(stop.order_id)
        lat, lon = stop.lat, stop.lon

    for number, stop in enumerate(ordered, 1):
        stop.seq = number
    return ordered, total_km
