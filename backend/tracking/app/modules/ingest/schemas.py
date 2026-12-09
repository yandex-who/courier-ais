from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TrackPointBase(BaseModel):
    """Поля точки, общие для внутреннего и публичного API."""

    lat: float = Field(..., ge=-90, le=90, examples=[59.9300])
    lon: float = Field(..., ge=-180, le=180, examples=[30.3400])
    recorded_at: datetime = Field(..., examples=["2026-12-07T12:00:00Z"])
    order_id: int | None = Field(None, examples=[1050])

    @field_validator("recorded_at", mode="before")
    @classmethod
    def _validate_recorded_at(cls, v: str | datetime) -> datetime:
        if isinstance(v, str):
            v = datetime.fromisoformat(v.replace("Z", "+00:00"))
        if v.tzinfo is None:
            from datetime import timezone
            v = v.replace(tzinfo=timezone.utc)
        return v


class TrackPointIn(TrackPointBase):
    courier_id: int = Field(..., gt=0, examples=[12])


class TrackPointBatchIn(BaseModel):
    points: Annotated[list[TrackPointIn], Field(..., min_length=1, max_length=1000)]


class TrackPointPublicIn(TrackPointBase):
    model_config = ConfigDict(extra="forbid")


class TrackPointBatchPublicIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: Annotated[list[TrackPointPublicIn], Field(..., min_length=1, max_length=1000)]


class TrackPointOut(BaseModel):
    courier_id: int
    lat: float
    lon: float
    recorded_at: datetime
    order_id: int | None = None


class TrackPointBatchResult(BaseModel):
    """Результат пакетной вставки."""
    inserted: int = Field(..., examples=[950])
    duplicates: int = Field(..., examples=[50])
    total: int = Field(..., examples=[1000])


class TrackPointIngestResult(BaseModel):
    inserted: bool = Field(..., examples=[True])
    courier_id: int = Field(..., examples=[12])
    recorded_at: datetime = Field(..., examples=["2026-12-07T12:00:00Z"])
