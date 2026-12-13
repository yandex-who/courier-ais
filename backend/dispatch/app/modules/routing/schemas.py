from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from common.geo import is_in_service_area


class GeocodeRequest(BaseModel):
    address: str = Field(..., min_length=1, max_length=500, examples=["Невский пр., д. 28"])


class GeoPoint(BaseModel):
    found: bool = Field(..., examples=[True])
    lat: float | None = Field(None, ge=-90, le=90, examples=[59.9355])
    lon: float | None = Field(None, ge=-180, le=180, examples=[30.3257])
    source: str = Field(..., examples=["yandex"])  # "yandex" | "cache" | "unavailable"
    degraded: bool = Field(False, examples=[False])

    @model_validator(mode="after")
    def validate_coordinates(self) -> "GeoPoint":
        if self.found and (self.lat is None or self.lon is None):
            raise ValueError("found=true требует lat и lon")
        if not self.found and (self.lat is not None or self.lon is not None):
            raise ValueError("found=false не должен содержать координаты")
        if not self.found and not self.degraded:
            raise ValueError("found=false требует degraded=true")
        return self


class GeocodeResponse(GeoPoint):
    pass


class RoutePoint(BaseModel):
    order_id: int = Field(..., examples=[1050])
    stop_type: str = Field(..., examples=["pickup"])  # "pickup" | "dropoff"
    address_text: str = Field(..., examples=["Невский пр., д. 28"])
    lat: float = Field(..., ge=-90, le=90, examples=[59.9355])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3257])
    seq: int = Field(..., ge=1, examples=[1])
    degraded: bool = Field(False, examples=[False])


class RouteBuildRequest(BaseModel):
    courier_id: int = Field(..., examples=[12])
    courier_lat: float = Field(..., ge=-90, le=90, examples=[59.9300])
    courier_lon: float = Field(..., ge=-180, le=180, examples=[30.3400])
    points: list[RoutePoint] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_service_area(self) -> "RouteBuildRequest":
        # Проверка относится только к построению нового маршрута. Ответы
        # GET /internal/routing/{courier_id} не валидируются: иначе уже
        # сохранённый маршрут с точкой вне зоны перестал бы читаться.
        if not is_in_service_area(self.courier_lat, self.courier_lon):
            raise ValueError(
                "courier position is outside the service area: "
                f"{self.courier_lat},{self.courier_lon}"
            )

        outside = [
            f"{point.order_id}:{point.stop_type} ({point.lat},{point.lon})"
            for point in self.points
            if not is_in_service_area(point.lat, point.lon)
        ]
        if outside:
            raise ValueError(
                "route points outside the service area: " + ", ".join(outside)
            )
        return self


class LineStringGeometry(BaseModel):
    """Геометрия маршрута в формате GeoJSON.

    Координаты идут в порядке GeoJSON: [lon, lat]. Это стандарт, который
    понимают картографические библиотеки; внутри проекта по-прежнему
    используем (lat, lon), конвертация — в from_latlon().
    """

    type: Literal["LineString"] = "LineString"
    coordinates: list[tuple[float, float]]

    @classmethod
    def from_latlon(cls, points: Sequence[tuple[float, float]]) -> "LineStringGeometry":
        return cls(coordinates=[(lon, lat) for lat, lon in points])


class RouteResponse(BaseModel):
    courier_id: int
    distance_km: float = Field(..., examples=[12.5])
    duration_min: int = Field(..., examples=[35])
    degraded: bool = Field(False, examples=[False])
    stops: list[RoutePoint]
    geometry: LineStringGeometry | None = None
    built_at: str  # ISO 8601
    # Служебное поле для пересчёта ETA: длительности участков OSRM.
    # В API не отдаётся и в БД не сохраняется.
    leg_durations_seconds: list[float] | None = Field(default=None, exclude=True)
