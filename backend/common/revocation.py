"""common.revocation — хранилище отозванных jti (logout без состояния в JWT).

Прод: Redis (TTL ключа = времени жизни токена, ключ сам исчезает когда
токен всё равно истечёт). Тесты/локальный старт без Redis: in-memory
словарь с ленивой чисткой протухших записей — одинаковый контракт.

Контракт асинхронный (ревью: методы звали async-клиент без await —
setex возвращал несохранённую coroutine, а bool(coroutine) == True
объявлял любой токен отозванным). Клиент создаётся через redis.asyncio,
поэтому revoke/is_revoked — корутины: вызывать только с `await`.

Почему ключ «до exp токена», а не навсегда: отзыв нужен ровно на срок
жизни токена; дольше хранить нет смысла (двойная бухгалтерия).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone


class RevocationStore(ABC):
    """Async-контракт: `await revoke(jti, ttl)` / `await is_revoked(jti)`."""

    @abstractmethod
    async def revoke(self, jti: str, ttl_seconds: int) -> None:
        """Отозвать jti на ttl_seconds секунд (до exp токена)."""

    @abstractmethod
    async def is_revoked(self, jti: str) -> bool:
        """True, если jti отозван и срок отзыва ещё не истёк."""


class InMemoryRevocationStore(RevocationStore):
    """Без Redis: словарь jti -> отозван-до. Для тестов и локального старта."""

    def __init__(self) -> None:
        self._revoked: dict[str, datetime] = {}

    async def revoke(self, jti: str, ttl_seconds: int) -> None:
        self._revoked[jti] = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)

    async def is_revoked(self, jti: str) -> bool:
        until = self._revoked.get(jti)
        if until is None:
            return False
        if datetime.now(timezone.utc) >= until:
            del self._revoked[jti]  # ленивая чистка: срок отзыва истёк
            return False
        return True


class RedisRevocationStore(RevocationStore):
    """Прод-вариант: ключ `revoked:<jti>` с EXPIRE = остаток жизни токена."""

    def __init__(self, redis_client) -> None:
        self.redis = redis_client

    async def revoke(self, jti: str, ttl_seconds: int) -> None:
        if ttl_seconds > 0:
            await self.redis.setex(f"revoked:{jti}", ttl_seconds, "1")

    async def is_revoked(self, jti: str) -> bool:
        return bool(await self.redis.exists(f"revoked:{jti}"))


def create_revocation_store(redis_url: str | None):
    """Фабрика: Redis, если задан URL, иначе in-memory.

    Redis-клиент создаётся ленивый (lazy) — приложение стартует даже если
    Redis ещё не поднялся; при недоступном Redis logout возвращает 503
    (fail-safe: не подтверждаем выход, если не можем сохранить отзыв).
    """
    if redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(redis_url, decode_responses=True)
            return RedisRevocationStore(client)
        except Exception:
            pass  # не собрали клиент (нет пакета/битый URL) — без Redis
    return InMemoryRevocationStore()
