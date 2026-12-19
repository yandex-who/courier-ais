"""couriers.max_active_orders default 3 -> 10

Revision ID: 0002_courier_limit_10
Revises: 0001_create_core_schema
Create Date: 2026-12-18 00:00:00.000000

Задача 9 плана работ: «статус пересчитывается по лимиту активных заказов
(по умолчанию 10)». Дефолт лимита поднимается с 3 до 10.

Существующие строки НЕ трогаем: курьеры с уже выставленным лимитом (в т.ч.
сид-данные и админские правки) сохраняют его — миграция меняет только
значение по умолчанию для новых профилей. Поднять лимит конкретному
курьеру — админская операция (M5), не миграция.

Обратная миграция возвращает дефолт 3 (для отката PR), тоже без правки
существующих строк.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_courier_limit_10"
down_revision: Union[str, None] = "0001_create_core_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "couriers",
        "max_active_orders",
        existing_type=sa.Integer(),
        server_default=sa.text("10"),
        schema="core",
    )


def downgrade() -> None:
    op.alter_column(
        "couriers",
        "max_active_orders",
        existing_type=sa.Integer(),
        server_default=sa.text("3"),
        schema="core",
    )
