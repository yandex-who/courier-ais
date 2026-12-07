from __future__ import annotations

from pydantic import BaseModel, Field, ConfigDict


class GeocodeRequest(BaseModel):
    address: str = Field(..., min_length=1, max_length=500, examples=["Невский пр., д. 28"])


class GeoPoint(BaseModel):
    lat: float = Field(..., ge=-90, le=90, examples=[59.9355])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3257])
    source: str = Field(..., examples=["yandex"])  # "yandex" | "cache" | "haversine"
    degraded: bool = Field(False, examples=[False])


class GeocodeResponse(BaseModel):
    lat: float = Field(..., ge=-90, le=90, examples=[59.9355])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3257])
    source: str = Field(..., examples=["yandex"])  # "yandex" | "cache" | "haversine"
    degraded: bool = Field(False, examples=[False])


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


class RouteResponse(BaseModel):
    courier_id: int
    distance_km: float = Field(..., examples=[12.5])
    duration_min: int = Field(..., examples=[35])
    degraded: bool = Field(False, examples=[False])
    stops: list[RoutePoint]
    built_at: str  # ISO 8601
