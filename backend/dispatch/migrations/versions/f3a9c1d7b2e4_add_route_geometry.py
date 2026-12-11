"""add route geometry

Revision ID: f3a9c1d7b2e4
Revises: 87806e61c1e6
Create Date: 2026-12-11 20:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "f3a9c1d7b2e4"
down_revision: Union[str, Sequence[str], None] = "87806e61c1e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "routes",
        sa.Column(
            "geometry",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        schema="dispatch",
    )


def downgrade() -> None:
    op.drop_column("routes", "geometry", schema="dispatch")
