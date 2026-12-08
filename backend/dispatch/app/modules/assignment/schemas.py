from datetime import datetime

from pydantic import BaseModel, Field


class CourierCandidate(BaseModel):
    courier_id: int

    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)

    active_orders: int = Field(..., ge=0)
    max_active_orders: int = Field(..., ge=1)

    is_on_shift: bool
    last_position_at: datetime | None = None


class SelectCourierRequest(BaseModel):
    pickup_lat: float = Field(..., ge=-90, le=90)
    pickup_lon: float = Field(..., ge=-180, le=180)

    is_test: bool = False
    auto_assign_disabled: bool = False


class SelectCourierResponse(BaseModel):
    courier_id: int | None = None
    distance_km: float | None = None
    degraded: bool = False
