"""webhook delivery url length

Revision ID: 9a1c2e3f4b5d
Revises: b7f3a9c2d1e4
Create Date: 2026-12-18 20:00:00.000000

URL вебхука партнёра хранится в core.partners.webhook_url как String(500),
а в notify.webhook_deliveries.url была String(200): длинный URL падал бы на
вставке. Выравниваем до 500.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9a1c2e3f4b5d"
down_revision: Union[str, Sequence[str], None] = "b7f3a9c2d1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "webhook_deliveries",
        "url",
        existing_type=sa.String(length=200),
        type_=sa.String(length=500),
        existing_nullable=False,
        schema="notify",
    )


def downgrade() -> None:
    op.alter_column(
        "webhook_deliveries",
        "url",
        existing_type=sa.String(length=500),
        type_=sa.String(length=200),
        existing_nullable=False,
        schema="notify",
    )
