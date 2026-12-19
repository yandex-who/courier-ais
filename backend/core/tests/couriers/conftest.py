"""Общие фикстуры тестов модуля couriers.

positions — подмена tracking-клиента (couriers/positions.py) для
API-тестов /internal/couriers/available: без сети. По умолчанию «у всех
курьеров есть свежая точка» (degraded=False — обычный путь); конкретный
тест может переключить fake.fresh = {...} или fake.error = ... и
проверить degraded-ветки (tracking недоступен → degraded, не 500).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


class FakePositions:
    """Подмена TrackingPositions: без сети, с настраиваемой свежестью.

    Контракт настоящего клиента (positions.py): has_position НИКОГДА не
    бросает — сетевая ошибка/не-200/кривой JSON внутри клиента превращаются
    в False («нет свежей точки»), поэтому ручка available не падает. Фейк
    повторяет то же поведение: error → False, а не исключение наружу.
    """

    def __init__(self) -> None:
        self.fresh: set[int] | None = None  # None — «свежие у всех»
        self.error: Exception | None = None
        self.calls: list[int] = []

    async def has_position(self, courier_id: int) -> bool:
        self.calls.append(courier_id)
        if self.error is not None:
            return False  # как реальный клиент: tracking «лежит» → нет точки
        if self.fresh is None:
            return True
        return courier_id in self.fresh


@pytest.fixture()
def positions(client: TestClient):
    from app.main import app
    from app.modules.couriers.positions import get_positions

    fake = FakePositions()
    app.dependency_overrides[get_positions] = lambda: fake
    try:
        yield fake
    finally:
        app.dependency_overrides.pop(get_positions, None)
