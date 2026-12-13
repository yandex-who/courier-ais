from __future__ import annotations

import asyncio
import contextlib
import logging

log = logging.getLogger(__name__)


class QueueSweeper:
    """Много событий подряд (смена, доставка, отказ) сливаются в один обход, чтобы не засыпать core запросами."""

    def __init__(self, workflow, *, interval_seconds: float = 30.0, min_gap_seconds: float = 1.0) -> None:
        self.workflow = workflow
        self.interval = interval_seconds
        self.min_gap = min_gap_seconds
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.runs = 0

    def request(self, reason: str = "") -> None:
        log.debug("queue sweep requested: %s", reason)
        self._wake.set()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.interval)
            except asyncio.TimeoutError:
                pass  # плановый обход: поймает пропущенные события и заказы, ждавшие данных
            self._wake.clear()
            try:
                await self.workflow.process_queue()
            except Exception:
                log.exception("queue sweep failed")
            self.runs += 1
            await asyncio.sleep(self.min_gap)

    def start(self) -> asyncio.Task:
        self._task = asyncio.create_task(self._loop(), name="queue-sweeper")
        return self._task

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
