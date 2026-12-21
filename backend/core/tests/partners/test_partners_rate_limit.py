"""Лимит запросов партнёра (задача 14): ≈100 req/мин → 429 + ревью PR.

Тесты работают с in-memory лимитером (Redis в тестах не поднимаем) —
счётчик обнуляется фикстурой перед каждым тестом. Логика фиксированного
окна одна и та же в Redis и memory реализациях, контракт 429 общий.

Ревью PR (новые группы):
- TestRedisLimiterFallback — настроенный, но недоступный Redis НЕ роняет
  партнёрские ручки в 500 (обещан in-memory fallback): ошибка Redis
  ловится, счётчик работает в памяти, лимит продолжает действовать;
- TestRegisterThrottle — открытая регистрация под простым throttling.
"""
from __future__ import annotations

import asyncio

import pytest

from app.config import PARTNER_RATE_LIMIT, PARTNER_REGISTER_RATE_LIMIT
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

    def test_limit_covers_settings_endpoints_too(self, client, memory_limiter):
        """Ревью PR: лимит висит на ВСЕХ аутентифицированных ручках
        партнёра — настройки (webhook/warehouse) и перевыпуск тоже
        расходуют квоту, не только заказы."""
        body = register_partner(client, name="Магазин «Настройки»")
        key = body["api_key"]
        pid = body["partner_id"]
        # Исчерпаем квоту любым способом.
        for i in range(PARTNER_RATE_LIMIT):
            r = create_partner_order(client, key, f"SET-{i}")
            assert r.status_code in (201, 422), r.text

        # Все «настройки» теперь 429 (лимит до бизнес-логики).
        r = client.put(
            "/v1/partners/webhook",
            json={"webhook_url": "https://shop.example/hook"},
            headers=partner_headers(key),
        )
        assert r.status_code == 429, r.text
        r = client.post("/v1/partners/key/reissue", headers=partner_headers(key))
        assert r.status_code == 429, r.text
        # warehouse без ограничения? нет — тоже 429:
        r = client.put(
            "/v1/partners/warehouse",
            json={"warehouse": {"text": "Склад", "lat": 59.92, "lon": 30.36}},
            headers=partner_headers(key),
        )
        assert r.status_code == 429, r.text
        assert pid  # partner создан (маркер для читаемости)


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


class _BrokenRedis:
    """Клиент Redis, который всегда падает (недоступный Redis)."""

    async def incr(self, key):
        raise ConnectionError("redis is down")

    async def expire(self, key, ttl):
        raise ConnectionError("redis is down")


class TestRedisLimiterFallback:
    """Ревью PR: недоступный Redis не должен давать 500 на партнёрских
    запросах — fallback в memory с продолжающим действовать лимитом."""

    async def test_broken_redis_does_not_raise(self):
        """Ошибка Redis не вылетает наружу: счётчик переходит в memory."""
        limiter = rl_mod.RedisRateLimiter(_BrokenRedis())
        # Первый hit: попробует Redis, упадёт, деградирует в memory → True.
        assert await limiter.hit(1) is True
        # Пока окно деградации активно — memory-счётчик (Redis не зовётся).
        assert await limiter.hit(1) is True

    async def test_degraded_memory_enforces_limit(self):
        """Деградировавший лимитер ПРОДОЛЖАЕТ ограничивать (не «всё открыто»):
        в memory-окне лимит PARTNER_RATE_LIMIT действует как обычно."""
        limiter = rl_mod.RedisRateLimiter(_BrokenRedis())
        for _ in range(PARTNER_RATE_LIMIT):
            assert await limiter.hit(7) is True
        assert await limiter.hit(7) is False  # 429, а не 500 и не «всё можно»

    async def test_redis_recovers_after_degradation_window(self):
        """После окна деградации Redis зовётся снова (восстановление)."""
        limiter = rl_mod.RedisRateLimiter(_BrokenRedis())
        assert await limiter.hit(1) is True  # деградация зафиксирована

        class _OkRedis:
            counter = 0

            async def incr(self, key):
                _OkRedis.counter += 1
                return _OkRedis.counter

            async def expire(self, key, ttl):
                return True

        limiter.redis = _OkRedis()
        limiter._degraded_until = 0.0  # окно деградации истекло
        assert await limiter.hit(1) is True
        assert _OkRedis.counter == 1  # Redis снова в строю


class TestRegisterThrottle:
    """Ревью PR: открытая POST /v1/partners/register под throttling."""

    def test_register_over_limit_429(self, client):
        """Больше PARTNER_REGISTER_RATE_LIMIT заявок/мин — 429, строки
        partners не создаются (спам отсекает и модерация, и throttling)."""
        from app.modules.partners import api as partners_api

        saved = partners_api.register_rate_limiter
        partners_api.register_rate_limiter = rl_mod.RegisterRateLimiter()
        try:
            for i in range(PARTNER_REGISTER_RATE_LIMIT):
                body = register_partner(client, name=f"Магазин спама {i}")
                assert body["status"] == "pending"
            # Следующая — сверх лимита: 429.
            r = client.post(
                "/v1/partners/register", json={"name": "Магазин спама X"}
            )
            assert r.status_code == 429, r.text
            assert r.json()["detail"]["code"] == "rate_limit_exceeded"
        finally:
            partners_api.register_rate_limiter = saved

    async def test_register_limiter_unit_per_window(self):
        """Счётчик общий на ручку: PARTNER_REGISTER_RATE_LIMIT удачных
        hit, дальше False; новое окно — с нуля."""
        import time

        limiter = rl_mod.RegisterRateLimiter()
        for _ in range(PARTNER_REGISTER_RATE_LIMIT):
            assert await limiter.hit(0) is True
        assert await limiter.hit(0) is False
        window = int(time.time() // rl_mod.PARTNER_RATE_WINDOW_SECONDS)
        limiter._counters = (window + 1, PARTNER_REGISTER_RATE_LIMIT)  # прошлый
        assert await limiter.hit(0) is True  # новое окно — с нуля
