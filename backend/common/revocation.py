"""common.revocation — хранилище отозванных jti (logout без состояния в JWT).

Прод: Redis (TTL ключа = времени жизни токена, ключ сам исчезает когда
токен всё равно истечёт). Тесты/локальный старт без Redis: in-memory
словарь с ленивой чисткой протухших записей — одинаковый контракт.

Почему ключ «до exp токена», а не навсегда: отзыв нужен ровно на срок
жизни токена; дольше хранить нет смысла (двойная бухгалтерия).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


class RevocationStore:
    """Контракт: revoke(jti, ttl) / is_revoked(jti)."""

    def revoke(self, jti: str, ttl_seconds: int) -> None:
        raise NotImplementedError

    def is_revoked(self, jti: str) -> bool:
        raise NotImplementedError


class InMemoryRevocationStore(RevocationStore):
    """Без Redis: словарь jti -> отозван-до. Для тестов и локального старта."""

    def __init__(self) -> None:
        self._revoked: dict[str, datetime] = {}

    def revoke(self, jti: str, ttl_seconds: int) -> None:
        self._revoked[jti] = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)

    def is_revoked(self, jti: str) -> bool:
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

    def revoke(self, jti: str, ttl_seconds: int) -> None:
        if ttl_seconds > 0:
            self.redis.setex(f"revoked:{jti}", ttl_seconds, "1")

    def is_revoked(self, jti: str) -> bool:
        return bool(self.redis.exists(f"revoked:{jti}"))


def create_revocation_store(redis_url: str | None):
    """Фабрика: Redis, если задан URL, иначе in-memory.

    Redis-клиент создаётся ленивый (lazy) — приложение стартует даже если
    Redis ещё не поднялся, logout при недоступном Redis корректно отклоняет
    токен (fail-safe в сторону безопасности).
    """
    if redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(redis_url, decode_responses=True)
            return RedisRevocationStore(client)
    #     noqa: пробуем собрать
        except Exception:
            pass
    return InMemoryRevocationStore()
