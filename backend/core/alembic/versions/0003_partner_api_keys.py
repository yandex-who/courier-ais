"""partners: webhook_secret + api_key как sha256-хэш

Revision ID: 0003_partner_api_keys
Revises: 0002_courier_limit_10
Create Date: 2026-12-19 00:00:00.000000

M4 (задачи 14–15 плана): партнёрская интеграция.

- `partners.api_key` отныне хранит sha256-hex ключа (64 символа — колонка
  String(64) не меняется ни по типу, ни по длине). Ключ показывается
  партнёру РОВНО один раз — при регистрации или перевыпуске; в БД лежит
  только хэш, как у паролей (план: «в БД хэш ключа»).
- `partners.webhook_secret` — секрет подписи исходящих вебхуков
  (HMAC-SHA256, заголовок X-Signature; шлёт notify, контракт — его модуль
webhooks/partner_client.py).
  Формат — 32 hex-символа, выдаётся вместе с ключом тоже один раз.
  Хранится открытым текстом: его должен читать подписывающий (notify),
  хэш, как у api_key, здесь не подходит.

Существующие строки: партнёров в проде нет (модуль был заглушкой v0);
legacy-ключи, записанные открытым текстом (тестовые сиды), аутентификацию
после этого не проходят — лечится перевыпуском
POST /v1/partners/key/reissue. Данных для миграции нет.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_partner_api_keys"
down_revision: Union[str, None] = "0002_courier_limit_10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "partners",
        sa.Column("webhook_secret", sa.String(64), nullable=True),
        schema="core",
    )
    # Комментарий в БД — документирует смену семантики колонки api_key
    # (раньше туда писали открытый текст «на будущее», теперь — хэш).
    op.execute(
        "COMMENT ON COLUMN core.partners.api_key IS "
        "'sha256-hex ключа X-API-Key (64 символа); сам ключ не хранится'"
    )


def downgrade() -> None:
    op.execute("COMMENT ON COLUMN core.partners.api_key IS ''")
    op.drop_column("partners", "webhook_secret", schema="core")
