import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from common.db import make_base
from common.outbox import ProcessedEventMixin

Base = make_base("notify")


class ProcessedEvent(ProcessedEventMixin, Base):
    __tablename__ = "processed_events"


class Notification(Base):
    """Строка = уведомление в одном канале (push или email).

    Consumer создаёт по строке на каждый канал. Строка channel='push' — это
    одновременно запись для экрана приложения и отправка пуша (пока мок).
    Строка channel='email' используется только для SMTP.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "event_id", "user_id", "channel", name="uq_notifications_event_user_channel"
        ),
        Index(
            "ix_notify_notifications_status_next_attempt_at",
            "status",
            "next_attempt_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    order_id: Mapped[int] = mapped_column(BigInteger, index=True)
    type: Mapped[str] = mapped_column(String(32))  # NotificationType
    channel: Mapped[str] = mapped_column(String(16))  # push | email
    text: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="pending", index=True
    )  # pending | sending | sent | failed | skipped
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Время захвата строки sender'ом. По нему зависшие sending-строки
    # возвращаются в pending после lease (см. claim_pending).
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    is_read: Mapped[bool] = mapped_column(Boolean, server_default=false())


class WebhookDelivery(Base):
    """Попытки доставки вебхука партнёру. Повторы до 3 раз с нарастающим интервалом."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True)
    partner_id: Mapped[int] = mapped_column(BigInteger, index=True)
    order_id: Mapped[int] = mapped_column(BigInteger)
    url: Mapped[str] = mapped_column(String(500))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), server_default="pending")  # pending | success | failed
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
