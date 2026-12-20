"""Лимит запросов партнёра (задача 14): ≈100 req/мин → 429.

Тесты работают с in-memory лимитером (Redis в тестах не поднимаем) —
счётчик обнуляется фикстурой перед каждым тестом. Логика фиксированного
окна одна и та же в Redis и memory реализациях, контракт 429 общий.
"""
from __future__ import annotations

import pytest

from app.config import PARTNER_RATE_LIMIT
from app.modules.partners import rate_limit as rl_mod
from tests.partners.conftest import (
    create_partner_order,
    partner_headers,
    register_partner,
)


@pytest.fixture()
def memory_limiter():
    """Свежий in-memory лимитер и сброс глобального в api-модуле."""
    from app.modules.partners import api as partners_api

    saved = partners_api.rate_limiter
    fresh = rl_mod.MemoryRateLimiter()
    partners_api.rate_limiter = fresh
    yield fresh
    partners_api.rate_limiter = saved


class TestRateLimit:
    def test_exhausted_limit_429(self, client, memory_limiter):
        body = register_partner(client, name="Магазин «Лимит»")
        key = body["api_key"]
        # Первые PARTNER_RATE_LIMIT запросов проходят, следующий — 429.
        for i in range(PARTNER_RATE_LIMIT):
            r = create_partner_order(client, key, f"RL-{i}")
            assert r.status_code in (201, 422), r.text  # валидные — 201
        over = create_partner_order(client, key, f"RL-{PARTNER_RATE_LIMIT}")
        assert over.status_code == 429, over.text
        assert over.json()["detail"]["code"] == "rate_limit_exceeded"

    def test_limit_counts_invalid_requests_too(self, client, memory_limiter):
        """Невалидный запрос тела тоже расходует квоту (лимит до бизнес-логики)."""
        body = register_partner(client, name="Магазин «Мусорные запросы»")
        key = body["api_key"]
        for _ in range(PARTNER_RATE_LIMIT):
            r = client.post(
                "/v1/partners/orders", json={}, headers=partner_headers(key)
            )
            assert r.status_code == 422
        r = create_partner_order(client, key, "RL-VALID")
        assert r.status_code == 429

    def test_limit_is_per_partner(self, client, memory_limiter):
        """Сосед не страдает: квота у каждого партнёра своя."""
        first = register_partner(client, name="Магазин «Потолок»")
        second = register_partner(client, name="Магазин «Сосед»")
        for i in range(PARTNER_RATE_LIMIT):
            create_partner_order(client, first["api_key"], f"P1-{i}")
        assert (
            create_partner_order(client, first["api_key"], "P1-EXTRA").status_code == 429
        )
        # Второй партнёр — fresh окно.
        assert (
            create_partner_order(client, second["api_key"], "P2-FIRST").status_code == 201
        )

    def test_window_resets_after_minute(self, client, memory_limiter):
        """Окно фиксированное: счётчик привязан к номеру окна, новый — с нуля."""
        body = register_partner(client, name="Магазин «Окно»")
        key = body["api_key"]
        assert create_partner_order(client, key, "W-1").status_code == 201
        # Имитируем «прошлую минуту»: счётчик в предыдущем окне исчерпан.
        window = memory_limiter._counters[body["partner_id"]][0]
        memory_limiter._counters[body["partner_id"]] = (
            window - 1,
            PARTNER_RATE_LIMIT,
        )
        # Текущее окно уже потратило 1 запрос (W-1) — лимит ещё не исчерпан.
        assert create_partner_order(client, key, "W-2").status_code == 201


class TestMemoryLimiterUnit:
    """Юнит-тесты in-memory лимитера без HTTP (та же логика, что в Redis)."""

    async def test_hit_counts_per_partner(self):
        limiter = rl_mod.MemoryRateLimiter()
        for _ in range(PARTNER_RATE_LIMIT):
            assert await limiter.hit(1)
        assert not await limiter.hit(1)
        assert await limiter.hit(2)  # другой партнёр — своя квота

    async def test_hit_new_window_resets(self):
        import time

        limiter = rl_mod.MemoryRateLimiter()
        window = int(time.time() // rl_mod.PARTNER_RATE_WINDOW_SECONDS)
        limiter._counters[7] = (window, PARTNER_RATE_LIMIT)
        # Следующее окно — счётчик перезаписывается с нуля.
        limiter._counters[7] = (window + 1, PARTNER_RATE_LIMIT)
        assert await limiter.hit(7)  # window+1 != window → сброс
