"""default partition for track_points

Revision ID: 0002_default_partition
Revises: f75d96e25e69
Create Date: 2026-12-07

track_points — партиционированная по recorded_at таблица. Без партиций
PostgreSQL не принимает вставки ("no partition of relation found for row").
Для v0 создаём DEFAULT-партицию: она принимает точки за любую дату.
Позже можно добавить помесячные партиции и удалить default.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002_default_partition"
down_revision: Union[str, None] = "f75d96e25e69"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS tracking.track_points_default "
        "PARTITION OF tracking.track_points DEFAULT"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tracking.track_points_default")
