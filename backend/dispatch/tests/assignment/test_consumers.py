"""Тесты подписчика courier.shift_changed в dispatch (репорт Макара).

on_shift_changed будит sweeper (обход очереди назначений) только когда
курьер стал кандидатом: free (вышел на смену / освободился слот) и busy
(на смене, но лимит ещё не полон — business тоже «на смене»). ending
(«заканчивает смену» — довозит последние заказы) и off (не на смене)
кандидатами не становятся: будить очередь незачем. Прежнее условие
«не off» будило бы sweeper и для ending.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

from common.enums import ShiftStatus
from common.event_models import CourierShiftChanged, EventEnvelope

from app.consumers import build_consumer


class _FakeSweeper:
    """Счётчик пробуждений: request() — единственное, что нужно consumer-у."""

    def __init__(self) -> None:
        self.requests: list[str] = []

    def request(self, reason: str = "") -> None:
        self.requests.append(reason)


class _FakeRecalc:
    def request(self, courier_id: int) -> None:
        pass


def _envelope(shift_status: ShiftStatus) -> EventEnvelope:
    """Конверт courier.shift_changed с данным статусом."""
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="courier.shift_changed",
        occurred_at=datetime.now(timezone.utc),
        producer="core",
        payload=CourierShiftChanged(
            courier_id=7, shift_status=shift_status, reason=None
        ).model_dump(mode="json"),
    )


def _run(handler, envelope) -> None:
    async def call():
        await handler(envelope, session=None)

    asyncio.run(call())


class TestOnShiftChangedSweeper:
    def _build(self) -> tuple[_FakeSweeper, object]:
        sweeper = _FakeSweeper()
        consumer = build_consumer(
            connection=None,
            session_factory=None,
            processed_event_model=None,
            workflow=None,
            sweeper=sweeper,
            recalc=_FakeRecalc(),
        )
        return sweeper, consumer

    def test_free_and_busy_wake_sweeper(self):
        """free (вышел на смену) и busy (на смене) — потенциальные
        кандидаты: sweeper получает запрос на обход очереди."""
        sweeper, consumer = self._build()
        handler = consumer.handlers["courier.shift_changed"]

        _run(handler, _envelope(ShiftStatus.FREE))
        _run(handler, _envelope(ShiftStatus.BUSY))

        assert len(sweeper.requests) == 2

    def test_ending_and_off_do_not_wake_sweeper(self):
        """ending («заканчивает смену», репорт Макара) и off не кандидаты:
        sweeper не просыпается — новых назначений для них не будет,
        а завершение ending→off ядро закрывает само."""
        sweeper, consumer = self._build()
        handler = consumer.handlers["courier.shift_changed"]

        _run(handler, _envelope(ShiftStatus.ENDING))
        _run(handler, _envelope(ShiftStatus.OFF))

        assert sweeper.requests == []
