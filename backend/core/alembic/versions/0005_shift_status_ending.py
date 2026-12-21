"""shiftstatus: + 'ending' («заканчивает смену», репорт Макара)

Revision ID: 0005_shift_status_ending
Revises: 0004_partner_webhook_backfill
Create Date: 2026-12-20 00:00:00.000000

Репорт Макара: POST /v1/couriers/shift/end возвращал 409 active_orders_exist,
пока у курьера есть активные заказы, а dispatch продолжал назначать ему
новые (условие «не off»). Курьер с непрерывным потоком заказов не мог ни
закрыть смену, ни перестать получать заказы.

Решение: промежуточный статус ending. shift/end с активными заказами теперь
отвечает 200 и ставит ending — активные заказы остаются за курьером, новые
не назначаются (кандидаты автоназначения — только free/busy), и когда
последний активный заказ закрыт (доставлен/отменён/отказ/снятие), ядро само
переводит курьера в off (shift_rules.resolve_shift_status). shift/start из
ending возвращает в free.

Миграция только расширяет enum core.shiftstatus значением 'ending' —
существующие строки не меняются (free/busy/off остаются валидными).
Строковых значений enum и их порядка она не трогает.

Postgres >= 12: ALTER TYPE ... ADD VALUE нельзя выполнять внутри
транзакции с уже использованным типом — alembic запускает миграции в
транзакции, поэтому значение добавляется в отдельной AUTOCOMMIT-транзакции
(операция идемпотентна на уровне транзакции: повторный ADD VALUE того же
литерала падает с duplicate value, что для откатов и не требуется —
downgrade удаляет значение только если оно не используется строками).
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_shift_status_ending"
down_revision: Union[str, None] = "0004_partner_webhook_backfill"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ENUM_NAME = "shiftstatus"
_NEW_VALUE = "ending"


def upgrade() -> None:
    # Отдельная AUTOCOMMIT-транзакция: ADD VALUE в Postgres нельзя совмещать
    # с другими операциями над тем же типом в одной транзакции.
    op.execute(
        f'ALTER TYPE core."{_ENUM_NAME}" ADD VALUE IF NOT EXISTS \'{_NEW_VALUE}\''
    )


def downgrade() -> None:
    # Postgres не умеет удалять отдельные значения enum: для полного отката
    # нужно пересоздать тип. Возврат на 0004 не предполагает живых ending-
    # строк (ядро на старой версии ending не ставит), поэтому просто
    # проверяем, что значение не используется, и оставляем тип как есть —
    # лишнее значение в enum на поведение старого кода не влияет.
    op.execute(
        'DO $$ BEGIN\n'
        '  IF EXISTS (\n'
        '    SELECT 1 FROM core.couriers\n'
        f'    WHERE shift_status::text = \'{_NEW_VALUE}\'\n'
        '  ) THEN\n'
        f'    RAISE EXCEPTION \'core.couriers still has shift_status={_NEW_VALUE}: '\
        'reassign those couriers before downgrading 0005\';\n'
        '  END IF;\n'
        'END $$;'
    )
