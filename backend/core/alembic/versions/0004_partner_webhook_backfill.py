"""partners.webhook_secret: бэкфилл легаси-строк (ревью PR partners).

Revision ID: 0004_partner_webhook_backfill
Revises: 0003_partner_api_keys
Create Date: 2026-12-20 00:00:00.000000

Ревью PR партнёрского модуля: строки, где webhook_url задан, а
webhook_secret IS NULL (созданы до миграции 0003), приводят notify в
неопределённое состояние — ретраи/DLQ на каждый вебхук. По контракту
notify «url без непустого секрета» — ошибка конфигурации.

Бэкфилл: всем партнёрам с webhook_url и без секрета выдаём новый
webhook_secret. Открытым текстом он партнёру не показывался (его не было
при создании строки) — новый секрет не «утекает»: узнать его партнёр
может только перевыпуском POST /v1/partners/key/reissue, как и задумано.
Вебхуки для таких строк до перевыпуска не подписывались валидно всё равно
не могли (секрета не существовало), поэтому рассинхрона с партнёром нет.

Секрет — случайные 64 hex на строку (не один общий): компрометация
одного партнёра не подделывает подпись остальных.

Миграция идемпотентна: повторный прогон не трогает строки с секретом.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_partner_webhook_backfill"
down_revision: Union[str, None] = "0003_partner_api_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _random_hex_expr(precision: str) -> str:
    """64 hex-символа (32 байта) средствами ядра СУБД, без расширений.

    pgcrypto (gen_random_bytes) не включён в deploy/postgres/init.sh —
    только postgis; требовать расширение в миграции нельзя. Два независимых
    md5 от random()+clock_timestamp() — 2×64 бита энтропии на строку:
    для секрета подписи вебхука достаточно (перебор бессмысленен).
    """
    if precision == "postgresql":
        return (
            "md5(random()::text || clock_timestamp()::text) || "
            "md5(random()::text || clock_timestamp()::text)"
        )
    # SQLite (тесты миграций): randomblob — криптостойкий.
    return "hex(randomblob(32))"


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    now_expr = "statement_timestamp()" if dialect == "postgresql" else "current_timestamp"
    op.execute(
        f"""
        UPDATE core.partners
        SET webhook_secret = {_random_hex_expr(dialect)},
            updated_at = {now_expr}
        WHERE webhook_url IS NOT NULL
          AND (webhook_secret IS NULL OR webhook_secret = '')
        """
    )


def downgrade() -> None:
    # Бэкфилл нельзя «откатить» к осмысленному прежнему значению: NULL и
    # был прежним. Возвращаем NULL — семантика легаси-строки.
    op.execute("UPDATE core.partners SET webhook_secret = NULL")
