from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

log = logging.getLogger(__name__)

PARTITION_RE = re.compile(r"^track_points_(\d{4})(\d{2})(\d{2})$")
DEFAULT_KEEP_DAYS = int(os.environ.get("TRACK_RETENTION_DAYS", "90"))
ENSURE_SQL = text("SELECT tracking.ensure_partition(:day)")
PURGE_DEFAULT_SQL = text("SELECT tracking.purge_default(:cutoff)")


def partition_day(name: str) -> date | None:
    match = PARTITION_RE.match(name)
    if not match:
        return None
    try:
        return date(*map(int, match.groups()))
    except ValueError:
        return None


def select_expired(names: Iterable[str], today: date, keep_days: int) -> list[str]:
    cutoff = today - timedelta(days=keep_days)
    return sorted(n for n in names if (d := partition_day(n)) is not None and d < cutoff)


class RetentionJob:
    LIST_SQL = text("""
            SELECT c.relname
            FROM pg_inherits i
            JOIN pg_class c ON c.oid = i.inhrelid
            JOIN pg_class p ON p.oid = i.inhparent
            JOIN pg_namespace ns ON ns.oid = p.relnamespace
            WHERE ns.nspname = 'tracking' AND p.relname = 'track_points'
        """)

    def __init__(
        self,
        engine: AsyncEngine | async_sessionmaker[AsyncSession],
        keep_days: int = DEFAULT_KEEP_DAYS,
        clock=lambda: datetime.now(timezone.utc),
    ) -> None:
        if keep_days < 1:
            raise ValueError("keep_days must be >= 1")
        self.engine, self.keep_days, self.clock = engine, keep_days, clock

    async def ensure_ahead(self, days_ahead: int = 7) -> None:
        today = self.clock().date()
        for offset in range(-1, days_ahead + 1):
            day = today + timedelta(days=offset)
            try:
                async with self.engine.begin() as conn:
                    await conn.execute(ENSURE_SQL, {"day": day})
            except Exception:
                log.exception("retention: cannot ensure partition for %s", day)

    async def purge_default(self) -> int:
        today = self.clock().date()
        cutoff = datetime.combine(
            today - timedelta(days=self.keep_days),
            time.min,
            tzinfo=timezone.utc,
        )
        async with self.engine.begin() as conn:
            purged = (await conn.execute(PURGE_DEFAULT_SQL, {"cutoff": cutoff})).scalar_one()
        if purged:
            log.info("retention: purged %d old rows from the default partition", purged)
        return purged

    async def run_once(self) -> list[str]:
        await self.ensure_ahead()
        today = self.clock().date()
        async with self.engine.begin() as conn:
            names = [row[0] for row in (await conn.execute(self.LIST_SQL)).all()]
        expired = select_expired(names, today, self.keep_days)
        dropped: list[str] = []
        for name in expired:
            assert PARTITION_RE.match(name)  # имя идёт в DDL: только проверенное регулярным выражением
            try:
                async with self.engine.begin() as conn:
                    await conn.execute(text(f'DROP TABLE IF EXISTS tracking."{name}"'))
                dropped.append(name)
                log.info("retention: dropped partition %s", name)
            except Exception:
                log.exception("retention: cannot drop partition %s", name)
        log.info("retention: kept %d days, dropped %d partitions: %s", self.keep_days, len(dropped), dropped or "-")
        await self.purge_default()
        return dropped


# сколько секунд осталось до ближайшего 03:00 UTC (cколько спать до след запуска)
def seconds_until(hour_utc: int, now: datetime) -> float:
    target = now.replace(hour=hour_utc, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def run_daily(job: RetentionJob, hour_utc: int = 3, run_on_start: bool = True) -> None:
    if run_on_start:
        try:
            await job.run_once()
        except Exception:
            log.exception("retention startup run failed")
    while True:
        await asyncio.sleep(seconds_until(hour_utc, datetime.now(timezone.utc)))
        try:
            await job.run_once()
        except Exception:
            log.exception("retention run failed")
