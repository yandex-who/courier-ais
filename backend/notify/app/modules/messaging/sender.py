from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from common import config

from .contacts import Contacts, ContactsUnavailable
from .planner import SUBJECTS

log = logging.getLogger(__name__)

PUSH, EMAIL = "push", "email"


def _fail(row, error: str, now: datetime, max_attempts: int, backoff_seconds: int) -> str:
    row.attempts = (row.attempts or 0) + 1
    row.last_error = error[:500]
    row.claimed_at = None
    if row.attempts >= max_attempts:
        row.status = "failed"
        row.next_attempt_at = None
    else:
        row.status = "pending"
        row.next_attempt_at = now + timedelta(seconds=backoff_seconds * row.attempts)
    return row.status


async def deliver_one(
    row,
    *,
    contacts,
    push,
    email,
    now: datetime,
    max_attempts: int = 3,
    backoff_seconds: int = 30,
    transient_max_attempts: int = 10,
    transient_backoff_seconds: int = 60,
    contacts_cache: dict[int, Contacts | None] | None = None,
) -> str:
    if row.user_id is None:
        row.status, row.last_error, row.claimed_at = "skipped", "no user", None
        return row.status

    # В одной пачке у пользователя обычно две строки (push и email) —
    # контакты запрашиваем один раз.
    if contacts_cache is not None and row.user_id in contacts_cache:
        found = contacts_cache[row.user_id]
    else:
        try:
            found = await contacts.get(row.user_id)
        except ContactsUnavailable as exc:
            # Core недоступен — это временная инфраструктурная ошибка,
            # она не должна сжигать короткий лимит попыток отправки.
            return _fail(
                row,
                f"contacts: {exc}",
                now,
                transient_max_attempts,
                transient_backoff_seconds,
            )
        if contacts_cache is not None:
            contacts_cache[row.user_id] = found

    if found is None:
        # Core пока не реализует GET /internal/users/{id}/contacts и отвечает 404.
        # Для dev это не должно ломать e-mail: MailHog принимает любой адрес.
        # Когда ручка появится, здесь будет реальный email; fallback останется
        # только для пользователей без контактов.
        found = Contacts(
            email=f"user-{row.user_id}@{config.NOTIFY_EMAIL_DOMAIN}",
            device_token=None,
        )

    try:
        if row.channel == PUSH:
            if not found.device_token:
                row.status, row.last_error, row.claimed_at = "skipped", "no device token", None
                row.next_attempt_at = None
                return row.status
            await push.send(
                found.device_token,
                SUBJECTS.get(row.type, "Уведомление"),
                row.text,
                data={"order_id": row.order_id, "type": row.type, "notification_id": row.id},
            )
            if getattr(push, "is_mock", False):
                # Мок пишет в лог, но реального пуша нет: не врём статусом sent.
                row.status, row.last_error, row.claimed_at = "skipped", "mock push provider", None
                row.next_attempt_at = None
                return row.status
        elif row.channel == EMAIL:
            if not found.email:
                row.status, row.last_error, row.claimed_at = "skipped", "no email", None
                row.next_attempt_at = None
                return row.status
            message_id = f"<notification-{row.id}@{config.NOTIFY_EMAIL_DOMAIN}>"
            await email.send(
                found.email,
                SUBJECTS.get(row.type, "Уведомление"),
                row.text,
                message_id=message_id,
            )
        else:
            row.status, row.last_error, row.claimed_at = "skipped", f"unknown channel {row.channel}", None
            row.next_attempt_at = None
            return row.status
    except Exception as exc:
        return _fail(
            row,
            f"{type(exc).__name__}: {exc}",
            now,
            max_attempts,
            backoff_seconds,
        )

    row.attempts = (row.attempts or 0) + 1
    row.status, row.sent_at, row.last_error = "sent", now, None
    row.next_attempt_at = None
    row.claimed_at = None
    return row.status


class NotificationSender:
    """Фоновый цикл доставки.

    Consumer уже закоммитил строки pending. Sender забирает их пачкой
    (FOR UPDATE SKIP LOCKED), сразу коммитит claim (строки получают статус
    sending), затем отправляет каждую строку в отдельной короткой транзакции.
    Поэтому сетевые вызовы не держат блокировки БД, а рестарт не теряет
    уведомления: зависшие sending-строки возвращаются в pending по lease.
    """

    def __init__(
        self,
        session_factory,
        repository,
        contacts,
        push,
        email,
        *,
        interval_seconds: float = 2.0,
        batch_size: int = 50,
        max_attempts: int = 3,
        backoff_seconds: int = 30,
        transient_max_attempts: int = 10,
        transient_backoff_seconds: int = 60,
        lease_seconds: int = 300,
        retention_days: int = 90,
        processed_retention_days: int = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.session_factory, self.repository = session_factory, repository
        self.contacts, self.push, self.email = contacts, push, email
        self.interval, self.batch, self.max_attempts, self.backoff = (
            interval_seconds,
            batch_size,
            max_attempts,
            backoff_seconds,
        )
        self.transient_max_attempts = transient_max_attempts
        self.transient_backoff = transient_backoff_seconds
        self.lease = lease_seconds
        self.retention_days = retention_days
        self.processed_retention_days = processed_retention_days
        self.clock = clock
        self._task: asyncio.Task | None = None
        self._last_cleanup: datetime | None = None

    async def run_once(self) -> dict[str, int]:
        stats: Counter[str] = Counter()

        # 1. Короткая транзакция: забрать строки и пометить sending.
        #    Commit освобождает FOR UPDATE-блокировки до сетевых вызовов.
        async with self.session_factory() as session, session.begin():
            rows = await self.repository.claim_pending(
                session, self.batch, lease_seconds=self.lease
            )
        if not rows:
            return {}

        # 2. Отправка каждой строки и сохранение результата в отдельной
        #    транзакции. Падение одной строки не откатывает остальные.
        contacts_cache: dict[int, Contacts | None] = {}
        for row in rows:
            try:
                status = await deliver_one(
                    row,
                    contacts=self.contacts,
                    push=self.push,
                    email=self.email,
                    now=self.clock(),
                    max_attempts=self.max_attempts,
                    backoff_seconds=self.backoff,
                    transient_max_attempts=self.transient_max_attempts,
                    transient_backoff_seconds=self.transient_backoff,
                    contacts_cache=contacts_cache,
                )
            except Exception as exc:
                status = _fail(
                    row,
                    f"{type(exc).__name__}: {exc}",
                    self.clock(),
                    self.max_attempts,
                    self.backoff,
                )

            stats[status] += 1
            try:
                async with self.session_factory() as session, session.begin():
                    await self.repository.save_result(session, row)
            except Exception:
                log.exception(
                    "failed to save notification %s; it will be retried after lease",
                    row.id,
                )
        return dict(stats)

    async def _maybe_cleanup(self) -> None:
        if self.retention_days <= 0 and self.processed_retention_days <= 0:
            return
        now = self.clock()
        if self._last_cleanup and now - self._last_cleanup < timedelta(hours=1):
            return
        try:
            async with self.session_factory() as session, session.begin():
                notifications, processed = await self.repository.cleanup(
                    session,
                    notification_days=self.retention_days,
                    processed_days=self.processed_retention_days,
                )
            self._last_cleanup = now
            if notifications or processed:
                log.info(
                    "notification cleanup: notifications=%s processed_events=%s",
                    notifications,
                    processed,
                )
        except Exception:
            log.exception("notification cleanup failed")
            # Не пытаться каждые 2 секунды, если, например, нет прав/таблицы.
            self._last_cleanup = now

    async def _loop(self) -> None:
        while True:
            try:
                await self._maybe_cleanup()
                stats = await self.run_once()
                if stats:
                    log.info("notification sender: %s", stats)
                else:
                    await asyncio.sleep(self.interval)
            except Exception:
                log.exception("notification sender failed")
                await asyncio.sleep(5)

    def start(self) -> asyncio.Task:
        if self._task and not self._task.done():
            return self._task
        self._task = asyncio.create_task(self._loop(), name="notification-sender")
        return self._task

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
