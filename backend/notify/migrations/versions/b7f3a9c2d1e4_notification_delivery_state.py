"""notification delivery state

Revision ID: b7f3a9c2d1e4
Revises: e2df29d421ad
Create Date: 2026-12-14 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "b7f3a9c2d1e4"
down_revision: Union[str, Sequence[str], None] = "e2df29d421ad"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Добавляем состояние доставки и привязку к событию.

    Таблица остаётся «строкой на канал»: channel уже создан в 0001 и нужен,
    чтобы push-строка была лентой уведомлений в приложении, а email-строка
    жила своей доставкой и своими повторами.
    """
    op.add_column(
        "notifications",
        sa.Column("event_id", sa.Uuid(), nullable=True),
        schema="notify",
    )
    # status добавляем nullable: строки, созданные до появления состояния
    # доставки, нельзя помечать pending. Иначе server_default='pending'
    # сделает их «новыми» и sender разошлёт всю историю повторно.
    op.add_column(
        "notifications",
        sa.Column("status", sa.String(length=16), nullable=True),
        schema="notify",
    )
    op.add_column(
        "notifications",
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        schema="notify",
    )
    op.add_column(
        "notifications",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        schema="notify",
    )
    op.add_column(
        "notifications",
        sa.Column("last_error", sa.Text(), nullable=True),
        schema="notify",
    )
    op.add_column(
        "notifications",
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        schema="notify",
    )
    op.add_column(
        "notifications",
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        schema="notify",
    )

    # Старые уведомления не отправлялись этим sender'ом: помечаем их
    # skipped, чтобы после деплоя не было массовой повторной рассылки.
    op.execute(
        "UPDATE notify.notifications "
        "SET status = 'skipped', "
        "    last_error = 'migration: pre-delivery row' "
        "WHERE status IS NULL"
    )
    op.alter_column(
        "notifications",
        "status",
        existing_type=sa.String(length=16),
        nullable=False,
        server_default="pending",
        schema="notify",
    )
    op.create_index(
        "ix_notify_notifications_status",
        "notifications",
        ["status"],
        unique=False,
        schema="notify",
    )
    op.create_index(
        "ix_notify_notifications_status_next_attempt_at",
        "notifications",
        ["status", "next_attempt_at"],
        unique=False,
        schema="notify",
    )
    op.create_unique_constraint(
        "uq_notifications_event_user_channel",
        "notifications",
        ["event_id", "user_id", "channel"],
        schema="notify",
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_notifications_event_user_channel",
        "notifications",
        type_="unique",
        schema="notify",
    )
    op.drop_index(
        "ix_notify_notifications_status_next_attempt_at",
        table_name="notifications",
        schema="notify",
    )
    op.drop_index("ix_notify_notifications_status", table_name="notifications", schema="notify")
    op.drop_column("notifications", "claimed_at", schema="notify")
    op.drop_column("notifications", "sent_at", schema="notify")
    op.drop_column("notifications", "last_error", schema="notify")
    op.drop_column("notifications", "next_attempt_at", schema="notify")
    op.drop_column("notifications", "attempts", schema="notify")
    op.drop_column("notifications", "status", schema="notify")
    op.drop_column("notifications", "event_id", schema="notify")
