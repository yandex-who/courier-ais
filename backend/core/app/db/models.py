"""
ORM-модели сервиса core (схема `core`).

Таблицы (6 шт.):
    users           — все пользователи (клиент / курьер / админ)
    couriers        — профиль курьера (1:1 к users, role=courier)
    partners        — внешние ИС (интернет-магазины)
    orders          — заказы (единственный, кто меняет заказ — модуль orders)
    status_history  — журнал переходов статуса заказа
    outbox_events   — outbox-паттерн (наследник OutboxEventMixin из common)

Перечисления и контракты берём из common.enums и common.event_models —
локальных копий НЕ заводим (правило: единый источник правды).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Integer as SAInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from common.enums import Initiator, OrderStatus, Role, ShiftStatus
from common.outbox import OutboxEventMixin

from app.db.base import TABLE_SCHEMA
from app.db.base import Base


# PK: BigInteger в Postgres; в SQLite autoincrement работает только у
# INTEGER PRIMARY KEY, поэтому для тестового движка — Integer-вариант.
_PK_TYPE = BigInteger().with_variant(SAInteger, "sqlite")


def _fk(table_col: str) -> str:
    """Полное имя колонки с текущей схемой (core.* или без схемы в тестах на SQLite)."""
    table, col = table_col.split(".")
    return f"{TABLE_SCHEMA}.{table}.{col}" if TABLE_SCHEMA else f"{table}.{col}"



# =====================================================================
# Хелпер для SAEnum: храним значения (created), а не имена (CREATED).
# values_callable=lambda e: [m.value for m in e]
# =====================================================================

def _enum(enum_cls) -> SAEnum:
    """SAEnum с values_callable — в БД пишутся значения enum-а, не имена."""
    return SAEnum(
        enum_cls,
        name=enum_cls.__name__.lower(),
        values_callable=lambda e: [m.value for m in e],
        schema=TABLE_SCHEMA,
    )


# =====================================================================
# users
# =====================================================================

class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("phone", name="uq_users_phone"),
        {"schema": TABLE_SCHEMA},
    )

    id: Mapped[int] = mapped_column(_PK_TYPE, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(_enum(Role), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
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
        {"schema": TABLE_SCHEMA},
    )

    id: Mapped[int] = mapped_column(_PK_TYPE, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey(_fk("users.id"), ondelete="CASCADE"), nullable=False
    )
    shift_status: Mapped[ShiftStatus] = mapped_column(
        _enum(ShiftStatus), nullable=False, default=ShiftStatus.OFF
    )
    vehicle_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Лимит активных заказов (задача 9: «по умолчанию 10»). Смена free/busy
    # пересчитывается по нему: shift_rules.resolve_shift_status.
    max_active_orders: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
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
        {"schema": TABLE_SCHEMA},
    )

    id: Mapped[int] = mapped_column(_PK_TYPE, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # sha256-hex ключа X-API-Key (миграция 0003): сам ключ не хранится,
    # показывается партнёру один раз. Уникальность хэша = уникальность ключа.
    api_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    default_warehouse: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    webhook_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Секрет подписи исходящих вебхуков (HMAC-SHA256, шлёт notify):
    # выдаётся вместе с ключом, показывается один раз. Плашки TEXT в
    # отличие от api_key не подходит — notify должен читать значение.
    webhook_secret: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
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
    Заказ. Сложные поля (адрес, получатель, посылка) — JSONB-колонки,
    структура которых соответствует Pydantic-схемам из common.event_models
    (Address) и app.modules.orders.schemas (Parcel, Recipient).

    ВАЖНО: ровно один источник заказа — либо client_id, либо partner_id
    (CHECK num_nonnulls(client_id, partner_id) = 1).
    """
    __tablename__ = "orders"
    # Ровно один источник: клиент ИЛИ партнёр. num_nonnulls — postgres-функция,
    # в тестах на SQLite constraint опускается (проверяется миграцией 0001).
    __table_args__ = (
        # Внешний номер должен быть уникален в рамках партнёра.
        UniqueConstraint("partner_id", "external_id", name="uq_orders_partner_external"),
        # Ровно один источник: клиент ИЛИ партнёр (в SQLite-тестах — без CHECK).
        *(
            [
                CheckConstraint(
                    "num_nonnulls(client_id, partner_id) = 1",
                    name="orders_has_exactly_one_source",
                )
            ]
            if TABLE_SCHEMA
            else []
        ),
        {"schema": TABLE_SCHEMA},
    )

    id: Mapped[int] = mapped_column(_PK_TYPE, primary_key=True, autoincrement=True)
    client_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(_fk("users.id"), ondelete="SET NULL"), nullable=True
    )
    courier_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(_fk("couriers.id"), ondelete="SET NULL"), nullable=True
    )
    partner_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(_fk("partners.id"), ondelete="SET NULL"), nullable=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    status: Mapped[OrderStatus] = mapped_column(
        _enum(OrderStatus), nullable=False, default=OrderStatus.CREATED
    )

    # Снимок адресов/посылки/получателя (JSONB).
    # Адрес — common.event_models.Address: {text, lat, lon, extra}
    pickup: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    dropoff: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    parcel: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    recipient: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auto_assign_disabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    expected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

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

    history: Mapped[list["StatusHistory"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


# =====================================================================
# status_history
# =====================================================================

class StatusHistory(Base):
    """Журнал переходов статуса заказа (для аудита и аналитики)."""
    __tablename__ = "status_history"
    __table_args__ = ({"schema": TABLE_SCHEMA},)

    id: Mapped[int] = mapped_column(_PK_TYPE, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey(_fk("orders.id"), ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[Optional[OrderStatus]] = mapped_column(_enum(OrderStatus), nullable=True)
    to_status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus), nullable=False)
    initiator: Mapped[Initiator] = mapped_column(_enum(Initiator), nullable=False)
    initiator_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    order: Mapped["Order"] = relationship(back_populates="history")


# =====================================================================
# outbox_events — наследник OutboxEventMixin из common
# =====================================================================

class OutboxEvent(Base, OutboxEventMixin):
    """
    Outbox-паттерн: события, которые надо опубликовать в RabbitMQ.
    Все колонки даёт OutboxEventMixin (id, event_id, event_type, payload,
    created_at, published_at). Лишних полей не добавляем.
    """
    __tablename__ = "outbox_events"
    __table_args__ = ({"schema": TABLE_SCHEMA},)
