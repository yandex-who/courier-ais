"""
ORM-модели схемы core.

Таблицы (6 шт., как требует постановка задачи):
    users           — все пользователи (клиент / курьер / админ)
    couriers        — профиль курьера (1:1 к users, role=courier)
    partners        — внешние ИС (интернет-магазины)
    orders          — заказы (единственный, кто меняет заказ — модуль orders)
    status_history  — журнал переходов статуса заказа
    outbox_events   — outbox-паттерн для публикации событий в RabbitMQ

Адреса, посылка и получатель хранятся как JSONB-колонки в orders (для v0).
При необходимости в следующей итерации можно вынести в отдельные таблицы.
"""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


# =====================================================================
# Перечисления (строковые значения совпадают со статус-машиной)
# =====================================================================

class UserRole(str, enum.Enum):
    CLIENT = "client"
    COURIER = "courier"
    ADMIN = "admin"


class UserStatus(str, enum.Enum):
    ACTIVE = "active"
    BLOCKED = "blocked"
    PENDING = "pending"  # для курьеров и партнёров — на модерации


class CourierShiftStatus(str, enum.Enum):
    OFF = "off"
    FREE = "free"
    BUSY = "busy"


class PartnerStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    BLOCKED = "blocked"


class OrderStatusDB(str, enum.Enum):
    """Совпадает по строковым значениям с app.modules.orders.status_machine.OrderStatus."""
    CREATED = "created"
    ASSIGNED = "assigned"
    PICKED_UP = "picked_up"
    IN_TRANSIT = "in_transit"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class InitiatorType(str, enum.Enum):
    CLIENT = "client"
    COURIER = "courier"
    PARTNER = "partner"
    ADMIN = "admin"
    SYSTEM = "system"


# =====================================================================
# users
# =====================================================================

class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("phone", name="uq_users_phone"),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    status: Mapped[UserStatus] = mapped_column(
        SAEnum(UserStatus, name="user_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=UserStatus.ACTIVE,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    courier_profile: Mapped[Optional["Courier"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


# =====================================================================
# couriers
# =====================================================================

class Courier(Base):
    __tablename__ = "couriers"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_couriers_user_id"),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("core.users.id", ondelete="CASCADE"), nullable=False
    )
    shift_status: Mapped[CourierShiftStatus] = mapped_column(
        SAEnum(
            CourierShiftStatus,
            name="courier_shift_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=CourierShiftStatus.OFF,
    )
    max_active_orders: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    current_lat: Mapped[Optional[float]] = mapped_column(nullable=True)
    current_lon: Mapped[Optional[float]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(back_populates="courier_profile")


# =====================================================================
# partners
# =====================================================================

class Partner(Base):
    __tablename__ = "partners"
    __table_args__ = (
        UniqueConstraint("api_key", name="uq_partners_api_key"),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    api_key: Mapped[str] = mapped_column(String(64), nullable=False)  # hash в реале
    status: Mapped[PartnerStatus] = mapped_column(
        SAEnum(
            PartnerStatus,
            name="partner_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=PartnerStatus.PENDING,
    )
    default_warehouse_address: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    webhook_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# =====================================================================
# orders
# =====================================================================

class Order(Base):
    """
    Заказ. Адреса, посылка и получатель — JSONB (для v0).
    Сложные поля (адрес, посылка, получатель) — отдельные JSONB-колонки,
    в которых лежат словари со структурой, описанной в Pydantic-схемах
    (Address / Parcel / Recipient).
    """
    __tablename__ = "orders"
    __table_args__ = (
        # У партнёрского заказа внешний номер должен быть уникален в рамках партнёра.
        UniqueConstraint("partner_id", "external_id", name="uq_orders_partner_external"),
        CheckConstraint(
            "client_id IS NOT NULL OR partner_id IS NOT NULL",
            name="ck_orders_has_source",
        ),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    client_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True
    )
    courier_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("core.couriers.id", ondelete="SET NULL"), nullable=True
    )
    partner_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("core.partners.id", ondelete="SET NULL"), nullable=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    status: Mapped[OrderStatusDB] = mapped_column(
        SAEnum(
            OrderStatusDB,
            name="order_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=OrderStatusDB.CREATED,
    )

    # Сложные поля как JSONB (v0). При необходимости вынести в отдельные таблицы.
    pickup_address: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    delivery_address: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    parcel: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    recipient: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Оптимистичная блокировка для безопасного обновления статуса.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# =====================================================================
# status_history
# =====================================================================

class StatusHistory(Base):
    """Журнал переходов статуса заказа (для аудита и аналитики)."""
    __tablename__ = "status_history"
    __table_args__ = ({"schema": "core"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("core.orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[Optional[OrderStatusDB]] = mapped_column(
        SAEnum(
            OrderStatusDB,
            name="order_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=True,
    )
    to_status: Mapped[OrderStatusDB] = mapped_column(
        SAEnum(
            OrderStatusDB,
            name="order_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    initiator_type: Mapped[InitiatorType] = mapped_column(
        SAEnum(
            InitiatorType,
            name="initiator_type",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    initiator_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# =====================================================================
# outbox_events
# =====================================================================

class OutboxEvent(Base):
    """
    Outbox-паттерн: события, которые надо опубликовать в RabbitMQ.
    Воркер читает записи с published_at IS NULL, публикует и ставит published_at.
    """
    __tablename__ = "outbox_events"
    __table_args__ = ({"schema": "core"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    aggregate_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
