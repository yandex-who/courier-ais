from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

OSRM_TIMEOUT_SECONDS = float(os.getenv("OSRM_TIMEOUT_SECONDS", "3.0"))


@dataclass(frozen=True, slots=True)
class OsrmRouteData:
    total_distance_meters: float
    total_duration_seconds: float
    leg_durations_seconds: list[float]
    geometry: list[tuple[float, float]]


class OsrmClient:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: float | None = None,
        profile: str = "driving",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = (
            base_url if base_url is not None else os.getenv("OSRM_URL", "")
        ).rstrip("/")
        self.timeout = (
            timeout
            if timeout is not None
            else float(os.getenv("OSRM_TIMEOUT_SECONDS", str(OSRM_TIMEOUT_SECONDS)))
        )
        self.profile = profile
        self._client = client

    async def _get(self, url: str, params: dict[str, str]) -> httpx.Response:
        if self._client is not None:
            return await self._client.get(url, params=params)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            return await client.get(url, params=params)

    async def get_route(
        self,
        points: Sequence[tuple[float, float]],
    ) -> OsrmRouteData | None:
        if not self.base_url or len(points) < 2:
            return None

        coord_str = ";".join(f"{lon},{lat}" for lat, lon in points)
        url = f"{self.base_url}/route/v1/{self.profile}/{coord_str}"
        params = {
            # simplified достаточно для отрисовки на телефоне и заметно
            # уменьшает payload по сравнению с full.
            "overview": "simplified",
            "geometries": "geojson",
            "steps": "false",
        }

        try:
            response = await self._get(url, params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("OSRM request failed, switching to degraded fallback: %s", exc)
            return None

        if payload.get("code") not in ("Ok", "OK") or not payload.get("routes"):
            logger.warning("OSRM returned non-OK status: %s", payload.get("code"))
            return None

        try:
            best_route = payload["routes"][0]
            legs = best_route.get("legs", [])
            raw_coords = best_route.get("geometry", {}).get("coordinates", [])
            return OsrmRouteData(
                total_distance_meters=float(best_route["distance"]),
                total_duration_seconds=float(best_route["duration"]),
                leg_durations_seconds=[float(leg["duration"]) for leg in legs],
                geometry=[(float(lat), float(lon)) for lon, lat in raw_coords],
            )
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("OSRM response has unexpected shape: %s", exc)
            return None
