"""tracking: ensure_partition с переносом из default, purge_default, секции на дни с данными и на неделю вперёд

Revision ID: 0003
Revises: 0002_default_partition
Create Date: 2026-12-17
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002_default_partition"
branch_labels = None
depends_on = None

ENSURE = """
CREATE OR REPLACE FUNCTION tracking.ensure_partition(day date) RETURNS void AS $$
DECLARE
    part text := format('track_points_%s', to_char(day, 'YYYYMMDD'));
    lo   timestamptz := day::timestamp AT TIME ZONE 'UTC';
    hi   timestamptz := (day + 1)::timestamp AT TIME ZONE 'UTC';
    def  text;
    moved text := '_moved_' || format('track_points_%s', to_char(day, 'YYYYMMDD'));
BEGIN
    -- Несколько реплик/воркеров могут создавать секции одновременно:
    -- сериализуем DDL внутри транзакции.
    PERFORM pg_advisory_xact_lock(hashtextextended('tracking.track_points_ddl', 0));

    IF to_regclass(format('tracking.%I', part)) IS NOT NULL THEN
        RETURN;
    END IF;

    SELECT c.relname INTO def
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'tracking.track_points'::regclass
      AND pg_get_expr(c.relpartbound, c.oid) = 'DEFAULT';

    IF def IS NOT NULL THEN   -- строки этого дня из default переносим во временную таблицу
        EXECUTE format('CREATE TEMP TABLE %I ON COMMIT DROP AS SELECT * FROM tracking.%I WHERE false', moved, def);
        EXECUTE format('WITH m AS (DELETE FROM tracking.%I WHERE recorded_at >= %L AND recorded_at < %L RETURNING *) '
                       'INSERT INTO %I SELECT * FROM m', def, lo, hi, moved);
    END IF;

    EXECUTE format('CREATE TABLE tracking.%I PARTITION OF tracking.track_points FOR VALUES FROM (%L) TO (%L)', part, lo, hi);

    IF def IS NOT NULL THEN   -- и возвращаем: теперь они попадут в новую секцию
        EXECUTE format('INSERT INTO tracking.track_points SELECT * FROM %I', moved);
    END IF;
END;
$$ LANGUAGE plpgsql
"""

PURGE = """
CREATE OR REPLACE FUNCTION tracking.purge_default(cutoff timestamptz) RETURNS bigint AS $$
DECLARE def text; n bigint := 0;
BEGIN
    SELECT c.relname INTO def
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'tracking.track_points'::regclass
      AND pg_get_expr(c.relpartbound, c.oid) = 'DEFAULT';
    IF def IS NULL THEN RETURN 0; END IF;
    EXECUTE format('DELETE FROM tracking.%I WHERE recorded_at < %L', def, cutoff);
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END;
$$ LANGUAGE plpgsql
"""

BACKFILL = """
DO $$
DECLARE days date[]; d date; def text;
BEGIN
    SELECT c.relname INTO def
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'tracking.track_points'::regclass
      AND pg_get_expr(c.relpartbound, c.oid) = 'DEFAULT';
    IF def IS NOT NULL THEN
        EXECUTE format('SELECT array_agg(DISTINCT (recorded_at AT TIME ZONE ''UTC'')::date) FROM tracking.%I', def) INTO days;
        FOREACH d IN ARRAY COALESCE(days, '{}'::date[]) LOOP
            PERFORM tracking.ensure_partition(d);
        END LOOP;
    END IF;
    FOR d IN SELECT (now() AT TIME ZONE 'UTC')::date + g FROM generate_series(-1, 7) g LOOP
        PERFORM tracking.ensure_partition(d);
    END LOOP;
END $$
"""


def upgrade() -> None:
    op.execute(ENSURE)
    op.execute(PURGE)

    keep_days = int(os.environ.get("TRACK_RETENTION_DAYS", "90"))
    if keep_days < 1:
        raise ValueError("TRACK_RETENTION_DAYS must be >= 1")
    # То, что уже старше срока хранения, не переносим в дневные секции.
    op.get_bind().execute(
        sa.text(
            "SELECT tracking.purge_default(now() - make_interval(days => :days))"
        ),
        {"days": keep_days},
    )
    op.execute(BACKFILL)


def downgrade() -> None:
    # Перенесённые данные и созданные секции остаются: downgrade откатывает
    # только функции, чтобы не удалить треки.
    op.execute("DROP FUNCTION IF EXISTS tracking.purge_default(timestamptz)")
    op.execute("DROP FUNCTION IF EXISTS tracking.ensure_partition(date)")
