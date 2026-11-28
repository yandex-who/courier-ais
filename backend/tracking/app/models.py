from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float
from sqlalchemy.orm import Mapped, mapped_column

from common.db import make_base

Base = make_base("tracking")


class TrackPoint(Base):
    __tablename__ = "track_points"
    __table_args__ = {"postgresql_partition_by": "RANGE (recorded_at)"}

    courier_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    order_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
