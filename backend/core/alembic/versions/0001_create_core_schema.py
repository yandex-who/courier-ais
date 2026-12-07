"""create core schema

Revision ID: 0001_create_core_schema
Revises:
Create Date: 2026-12-06 00:00:00.000000

Создаёт все 6 таблиц в схеме core (саму схему создаёт deploy/postgres/init.sh):
    users, couriers, partners, orders, status_history, outbox_events

Первая миграция. Все enum-типы создаются в схеме core.
Хранятся значения (created), а не имена (CREATED).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_create_core_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ---------------------------------------------------------------------
# Хелперы для создания/удаления enum-типов в схеме core
# ---------------------------------------------------------------------

def _enum_create(name: str, values: list[str]) -> None:
    # Значения — статические константы из кода, поэтому подставляем их в SQL напрямую.
    quoted_values = ", ".join(f"'{v}'" for v in values)
    op.execute(f'CREATE TYPE core."{name}" AS ENUM ({quoted_values})')


def _enum_drop(name: str) -> None:
    op.execute(f'DROP TYPE core."{name}"')


def _enum_type(name: str) -> postgresql.ENUM:
    """Тип для колонки: enum уже создан _enum_create, повторно не создаём."""
    values = next(values for enum_name, values in _ENUMS if enum_name == name)
    return postgresql.ENUM(*values, name=name, schema="core", create_type=False)


# Имена enum-ов: lowercase-имя-класса, значения совпадают с common.enums.
_ENUMS = [
    ("role",              ["client", "courier", "admin"]),
    ("orderstatus",       ["created", "assigned", "picked_up", "in_transit", "delivered", "cancelled"]),
    ("shiftstatus",       ["free", "busy", "off"]),
    ("initiator",         ["client", "courier", "admin", "partner", "system"]),
]


def upgrade() -> None:
    # 1. Схему core создаёт deploy/postgres/init.sh (у роли нет CREATE на всю БД).

    # 2. Создать enum-типы в схеме core.
    for name, values in _ENUMS:
        _enum_create(name, values)

    # 3. users
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", _enum_type("role"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("phone", name="uq_users_phone"),
        schema="core",
    )

    # 4. couriers
    op.create_table(
        "couriers",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(),
                  sa.ForeignKey("core.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shift_status", _enum_type("shiftstatus"),
                  nullable=False, server_default="off"),
        sa.Column("vehicle_type", sa.String(20), nullable=True),
        sa.Column("max_active_orders", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("current_lat", sa.Float(), nullable=True),
        sa.Column("current_lon", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_couriers_user_id"),
        schema="core",
    )

    # 5. partners
    op.create_table(
        "partners",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("api_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("default_warehouse", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("webhook_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("api_key", name="uq_partners_api_key"),
        schema="core",
    )

    # 6. orders
    op.create_table(
        "orders",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.BigInteger(),
                  sa.ForeignKey("core.users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("courier_id", sa.BigInteger(),
                  sa.ForeignKey("core.couriers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("partner_id", sa.BigInteger(),
                  sa.ForeignKey("core.partners.id", ondelete="SET NULL"), nullable=True),
        sa.Column("external_id", sa.String(100), nullable=True),
        sa.Column("status", _enum_type("orderstatus"),
                  nullable=False, server_default="created"),
        sa.Column("pickup", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dropoff", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("parcel", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("recipient", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("is_test", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("auto_assign_disabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("expected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("partner_id", "external_id", name="uq_orders_partner_external"),
        sa.CheckConstraint(
            "num_nonnulls(client_id, partner_id) = 1",
            name="orders_has_exactly_one_source",
        ),
        schema="core",
    )
    op.create_index("ix_orders_status", "orders", ["status"], schema="core")
    op.create_index("ix_orders_client_id", "orders", ["client_id"], schema="core")
    op.create_index("ix_orders_courier_id", "orders", ["courier_id"], schema="core")
    op.create_index("ix_orders_partner_id", "orders", ["partner_id"], schema="core")

    # 7. status_history
    op.create_table(
        "status_history",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.BigInteger(),
                  sa.ForeignKey("core.orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_status", _enum_type("orderstatus"), nullable=True),
        sa.Column("to_status", _enum_type("orderstatus"), nullable=False),
        sa.Column("initiator", _enum_type("initiator"), nullable=False),
        sa.Column("initiator_id", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        schema="core",
    )
    op.create_index("ix_status_history_order_id", "status_history", ["order_id"], schema="core")

    # 8. outbox_events
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("event_id", name="uq_outbox_events_event_id"),
        schema="core",
    )
    op.create_index("ix_outbox_events_event_type", "outbox_events", ["event_type"], schema="core")
    op.create_index("ix_outbox_events_created_at", "outbox_events", ["created_at"], schema="core")
    # Частичный индекс по неотправленным событиям — то, что читает OutboxRelay.
    op.create_index(
        "ix_outbox_events_unpublished",
        "outbox_events",
        ["id"],
        postgresql_where=sa.text("published_at IS NULL"),
        schema="core",
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_events_unpublished", schema="core")
    op.drop_index("ix_outbox_events_created_at", schema="core")
    op.drop_index("ix_outbox_events_event_type", schema="core")
    op.drop_table("outbox_events", schema="core")

    op.drop_index("ix_status_history_order_id", schema="core")
    op.drop_table("status_history", schema="core")

    op.drop_index("ix_orders_partner_id", schema="core")
    op.drop_index("ix_orders_courier_id", schema="core")
    op.drop_index("ix_orders_client_id", schema="core")
    op.drop_index("ix_orders_status", schema="core")
    op.drop_table("orders", schema="core")

    op.drop_table("partners", schema="core")
    op.drop_table("couriers", schema="core")
    op.drop_table("users", schema="core")

    # Удалить enum-типы.
    for name, _ in reversed(_ENUMS):
        _enum_drop(name)

    # Схему core НЕ удаляем — её могут использовать и другие сервисы.
