from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import httpx

from .partner_client import PartnerConfigUnavailable
from .signing import canonical_body, sign
from .url_policy import is_allowed

log = logging.getLogger(__name__)


def delays_from_env() -> tuple[int, ...]:
    raw = os.environ.get("WEBHOOK_RETRY_DELAYS_SECONDS", "60,300,1800")
    return tuple(int(x) for x in raw.split(",") if x.strip())


async def attempt_delivery(
    row, *, http, secret: str, delays: tuple[int, ...], now: datetime, allow_private: bool = False,
) -> str:
    """Одна попытка. Меняет поля записи, возвращает итоговый статус: success, pending (будет повтор) или failed."""
    if not is_allowed(row.url, allow_private):
        row.attempts = (row.attempts or 0) + 1
        row.status, row.last_error = "failed", "url_not_allowed"   # повторять бесполезно
        return row.status

    body = canonical_body(row.payload)
    headers = {
        "Content-Type": "application/json",
        "X-Signature": sign(body, secret),
        "X-Event-Id": str(row.event_id),                       # партнёр дедуплицирует повторы по нему
        "X-Delivery-Attempt": str((row.attempts or 0) + 1),
    }
    error: str | None
    try:
        response = await http.post(row.url, content=body, headers=headers)
        error = None if 200 <= response.status_code < 300 else f"HTTP {response.status_code}"
    except Exception as exc:
        error = type(exc).__name__

    row.attempts = (row.attempts or 0) + 1
    if error is None:
        row.status, row.last_error, row.next_attempt_at = "success", None, None
        return row.status

    row.last_error = error
    if row.attempts > len(delays):                 # исчерпали первую отправку и все повторы
        row.status, row.next_attempt_at = "failed", None
    else:
        row.next_attempt_at = now + timedelta(seconds=delays[row.attempts - 1])
    return row.status


class WebhookSender:
    def __init__(self, session_factory, repository, partners, http, *, delays: tuple[int, ...] | None = None,
                 interval_seconds: float = 5.0, batch_size: int = 20, allow_private: bool | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.session_factory, self.repository, self.partners, self.http = session_factory, repository, partners, http
        self.delays = delays if delays is not None else delays_from_env()
        self.interval, self.batch, self.clock = interval_seconds, batch_size, clock
        self.allow_private = allow_private if allow_private is not None else os.environ.get("WEBHOOK_ALLOW_PRIVATE", "false").lower() == "true"
        self._task: asyncio.Task | None = None

    async def run_once(self) -> dict[str, int]:
        stats: Counter[str] = Counter()
        async with self.session_factory() as session, session.begin():
            for row in await self.repository.claim_due(session, self.batch):
                try:
                    config = await self.partners.get(row.partner_id)
                except PartnerConfigUnavailable as exc:
                    # секрета нет, подписать нечем: считаем попыткой и ждём следующей
                    row.attempts = (row.attempts or 0) + 1
                    row.last_error = f"partner config: {exc}"
                    if row.attempts > len(self.delays):
                        row.status = "failed"
                    else:
                        row.next_attempt_at = self.clock() + timedelta(seconds=self.delays[row.attempts - 1])
                    stats[row.status] += 1
                    continue
                if config is None:
                    row.attempts, row.status, row.last_error = (row.attempts or 0) + 1, "failed", "partner_gone"
                    stats["failed"] += 1
                    continue
                if not config.secret:
                    row.attempts = (row.attempts or 0) + 1
                    row.status, row.last_error, row.next_attempt_at = "failed", "webhook secret is empty", None
                    stats["failed"] += 1
                    continue
                status = await attempt_delivery(row, http=self.http, secret=config.secret, delays=self.delays,
                                                now=self.clock(), allow_private=self.allow_private)
                stats[status] += 1
                log.info("webhook delivery=%s order=%s attempt=%s -> %s", row.id, row.order_id, row.attempts, status)
        return dict(stats)

    async def _loop(self) -> None:
        while True:
            try:
                if not await self.run_once():
                    await asyncio.sleep(self.interval)
            except Exception:
                log.exception("webhook sender failed")
                await asyncio.sleep(5)

    def start(self) -> asyncio.Task:
        self._task = asyncio.create_task(self._loop(), name="webhook-sender")
        return self._task

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
