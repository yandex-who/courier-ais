"""
Rate limiter партнёрских запросов (M4, задача 14: ≈100 req/мин → 429).

Fixed window по партнёру: ключ Redis `partner:rl:{partner_id}:{window}`,
TTL окна + запас. Окна фиксированные (не скользящие): на границе двух окон
пиками можно проскочить до 2×LIMIT за 60 с — осознанное упрощение для
«примерно 100 в минуту», как в плане. Внутри одного окна — жёсткий лимит.

Хранение: Redis, если задан PARTNER_REDIS_URL или REVOCATION_REDIS_URL
(тот же инстанс, другая префикс-неймспейс), иначе in-memory (один
инстанс core / локальная разработка — как у RevocationStore). In-memory
счётчики не переживают рестарт и не общаются между репликами — в проде
с несколькими core обязан быть Redis.

Ревью PR: настроенный, но НЕДОСТУПНЫЙ Redis не должен ронять партнёрские
ручки в 500 (обещан in-memory fallback). Ошибка Redis на hit() ловится:
лимитер временно работает в памяти (fail-open по доступности, лимит при
этом продолжает действовать — не «открыто всё»), периодически пробуя
вернуться к Redis (RETRY_SECONDS). Деградация видна в логах (warning
один раз на переключение, не на каждый запрос).
"""
from __future__ import annotations

import logging
import time

from app.config import (
    PARTNER_RATE_LIMIT,
    PARTNER_RATE_WINDOW_SECONDS,
    PARTNER_REDIS_URL,
    PARTNER_REGISTER_RATE_LIMIT,
)

log = logging.getLogger(__name__)

# Запас TTL поверх окна: ключ живёт чуть дольше окна, чтобы лежалые
# счётчики исчезали сами (и не копились в Redis).
_TTL_GRACE_SECONDS = 5

# Как часто пробуем вернуть счётчик в Redis после деградации в память.
_RETRY_REDIS_SECONDS = 30.0


class RateLimiter:
    """Проверять «не исчерпан ли лимит запросов партнёра»."""

    async def hit(self, partner_id: int) -> bool:
        """Засчитать запрос. True — лимит позволяет, False — исчерпан (429)."""
        raise NotImplementedError


class RedisRateLimiter(RateLimiter):
    """Счётчик в Redis: INCR + EXPIRE в одном окне.

    Ошибка Redis на любом шаге — это деградация лимитера, не партнёра:
    считаем in-memory до конца окна отказа и пробуем Redis снова.
    """

    PREFIX = "partner:rl"

    def __init__(self, redis_client) -> None:
        self.redis = redis_client
        self._memory = MemoryRateLimiter()
        self._degraded_until = 0.0  # до какого момента работаем в памяти
        self._degraded_logged = False

    async def _redis_hit(self, partner_id: int) -> bool:
        window = int(time.time() // PARTNER_RATE_WINDOW_SECONDS)
        key = f"{self.PREFIX}:{partner_id}:{window}"
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(
                key, PARTNER_RATE_WINDOW_SECONDS + _TTL_GRACE_SECONDS
            )
        return count <= PARTNER_RATE_LIMIT

    async def hit(self, partner_id: int) -> bool:
        now = time.monotonic()
        if now >= self._degraded_until:
            try:
                return await self._redis_hit(partner_id)
            except Exception as e:
                # Любая ошибка клиента (ConnectionError, TimeoutError, …) —
                # в деградацию: 500-х на партнёрских ручках быть не должно.
                self._degraded_until = now + _RETRY_REDIS_SECONDS
                self._degraded_logged = False
                log.warning(
                    "partner rate limiter: redis unavailable (%s), "
                    "in-memory fallback for %ss — 500s on partner endpoints "
                    "are NOT expected",
                    e, _RETRY_REDIS_SECONDS,
                )
        if not self._degraded_logged:
            self._degraded_logged = True
            log.warning("partner rate limiter: degraded to in-memory window")
        return await self._memory.hit(partner_id)


class MemoryRateLimiter(RateLimiter):
    """In-memory fallback: {partner_id: (window, count)} — без внешних зависимостей."""

    def __init__(self) -> None:
        self._counters: dict[int, tuple[int, int]] = {}

    async def hit(self, partner_id: int) -> bool:
        window = int(time.time() // PARTNER_RATE_WINDOW_SECONDS)
        current = self._counters.get(partner_id)
        if current is None or current[0] != window:
            self._counters[partner_id] = (window, 1)
            return True
        count = current[1] + 1
        self._counters[partner_id] = (window, count)
        # Ленивая чистка: таблица растёт только числом партнёров, окна
        # само-вытесняются перезаписью, но застрахуемся от роста.
        if len(self._counters) > 10_000:
            self._counters = {
                pid: pair for pid, pair in self._counters.items()
                if pair[0] == window
            }
        return count <= PARTNER_RATE_LIMIT


class RegisterRateLimiter(RateLimiter):
    """Простое throttling открытой регистрации (ревью PR: ручка вообще
    без ограничений). Один общий счётчик (не на партнёра — партнёра ещё
    нет): IP не используем (за NAT'ом все «один»), отдельный маленький
    лимит PARTNER_REGISTER_RATE_LIMIT запросов/мин на процесс. Спам-заявки
    как и раньше отсеет модерация — это защита от бессмысленного
    автопролива ручки."""

    def __init__(self) -> None:
        self._counters: tuple[int, int] = (0, 0)

    async def hit(self, partner_id: int) -> bool:
        """partner_id игнорируется — счётчик общий на ручку register."""
        window = int(time.time() // PARTNER_RATE_WINDOW_SECONDS)
        count_window, count = self._counters
        if count_window != window:
            count_window, count = window, 0
        count += 1
        self._counters = (count_window, count)
        return count <= PARTNER_REGISTER_RATE_LIMIT


def create_rate_limiter(redis_url: str | None = None) -> RateLimiter:
    """Redis-лимитер, если URL задан и клиент импортируется; иначе in-memory.

    Ошибка подключения при старте — не fatal: падаем на in-memory с warning
    (как RevocationStore), сервис остаётся рабочим. Недоступность Redis ПО
    ХОДУ работы ловит сам RedisRateLimiter.hit (см. класс).
    """
    url = redis_url or PARTNER_REDIS_URL
    if not url:
        # Тот же Redis, что и для отзыва токенов, по умолчанию.
        from app.config import REVOCATION_REDIS_URL

        url = REVOCATION_REDIS_URL
    if url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(url, decode_responses=True)
            return RedisRateLimiter(client)
        except Exception as e:  # pragma: no cover — защита от экзотики
            log.warning("partner rate limiter: redis unavailable (%s), memory fallback", e)
    return MemoryRateLimiter()
