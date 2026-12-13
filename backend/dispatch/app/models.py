from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, SmallInteger, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, DISPATCH_SCHEMA
from common.outbox import ProcessedEventMixin


class ProcessedEvent(ProcessedEventMixin, Base):
    __tablename__ = "processed_events"


class Route(Base):
    """Актуальный маршрут курьера. Один на курьера: при пересчёте обновляется (M8)."""

    __tablename__ = "routes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    courier_id: Mapped[int] = mapped_column(BigInteger, unique=True)  # ссылка на core по id, без FK
    distance_km: Mapped[float] = mapped_column(Float)
    duration_min: Mapped[int] = mapped_column()
    # true: OSRM недоступен (маршрут по прямой) или неизвестна позиция курьера
    degraded: Mapped[bool] = mapped_column(default=False)
    # GeoJSON LineString: {"type": "LineString", "coordinates": [[lon, lat], ...]}.
    # None, если геометрию построить не удалось (например, старые записи).
    geometry: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    stops: Mapped[list["Stop"]] = relationship(back_populates="route", order_by="Stop.seq", cascade="all, delete-orphan")


class Stop(Base):
    __tablename__ = "stops"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    route_id: Mapped[int] = mapped_column(ForeignKey("dispatch.routes.id", ondelete="CASCADE"), index=True)
    order_id: Mapped[int] = mapped_column(BigInteger)
    stop_type: Mapped[str] = mapped_column(String(16))  # pickup | dropoff
    seq: Mapped[int] = mapped_column(SmallInteger)
    address_text: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    planned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    route: Mapped[Route] = relationship(back_populates="stops")
