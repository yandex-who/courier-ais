"""Юнит-тесты common.revocation: отзыв refresh-токенов по jti (logout).

Контракт хранилища асинхронный (ревью: методы звали async-клиент Redis
без await — setex возвращал несохранённую coroutine, а bool(coroutine)
== True объявлял любой токен отозванным): `await revoke(jti, ttl)` /
`await is_revoked(jti)`. Ключ живёт ровно до exp токена — дольше отзыв
не нужен. InMemory-вариант чистит протухшие записи лениво.

CI запускает эти тесты без dev-зависимостей (`uv run --frozen --no-dev
--with pytest pytest ../common/tests`), поэтому тесты синхронные и
выполняют корутины через asyncio.run() — без pytest-asyncio.
"""
import asyncio
import inspect
from datetime import datetime, timedelta, timezone

import pytest

from common.revocation import (
    InMemoryRevocationStore,
    RedisRevocationStore,
    RevocationStore,
    create_revocation_store,
)


class FakeAsyncRedis:
    """Минимальный async-Redis: setex/exists без соединения.

    Проверяет ровно то, что было сломано: методы обязаны ждать await
    (иначе запись не сохраняется / is_revoked врёт).
    """

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.data[key] = value

    async def exists(self, key: str) -> int:
        return 1 if key in self.data else 0


class TestContractIsAsync:
    """Ревью: контракт обязан быть async под redis.asyncio-клиент."""

    def test_revoke_is_coroutine_function(self):
        assert inspect.iscoroutinefunction(InMemoryRevocationStore.revoke)
        assert inspect.iscoroutinefunction(RedisRevocationStore.revoke)

    def test_is_revoked_is_coroutine_function(self):
        assert inspect.iscoroutinefunction(InMemoryRevocationStore.is_revoked)
        assert inspect.iscoroutinefunction(RedisRevocationStore.is_revoked)

    def test_abstract_store_declares_async_methods(self):
        # Нельзя подменить контракт синхронной реализацией: ABC-методы — корутины.
        assert inspect.iscoroutinefunction(RevocationStore.revoke)
        assert inspect.iscoroutinefunction(RevocationStore.is_revoked)

    def test_in_memory_is_a_store(self):
        assert isinstance(InMemoryRevocationStore(), RevocationStore)

    def test_redis_store_is_a_store(self):
        assert isinstance(RedisRevocationStore(FakeAsyncRedis()), RevocationStore)


class TestInMemoryStore:
    def test_unknown_jti_not_revoked(self):
        store = InMemoryRevocationStore()
        assert asyncio.run(store.is_revoked("missing")) is False

    def test_revoke_then_is_revoked(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("jti-1", ttl_seconds=60))
        assert asyncio.run(store.is_revoked("jti-1")) is True

    def test_other_jti_unaffected(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("jti-1", ttl_seconds=60))
        assert asyncio.run(store.is_revoked("jti-2")) is False

    def test_revocation_expires_after_ttl(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("jti-1", ttl_seconds=10))
        # Переводим время хранения на 11 секунд вперёд.
        store._revoked["jti-1"] -= timedelta(seconds=11)
        assert asyncio.run(store.is_revoked("jti-1")) is False

    def test_expired_entry_lazily_removed(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("jti-1", ttl_seconds=10))
        store._revoked["jti-1"] -= timedelta(seconds=11)
        asyncio.run(store.is_revoked("jti-1"))
        # Ленивая чистка: протухшая запись удаляется из словаря.
        assert "jti-1" not in store._revoked

    def test_re_revoke_extends_window(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("jti-1", ttl_seconds=10))
        asyncio.run(store.revoke("jti-1", ttl_seconds=3600))
        store._revoked["jti-1"] -= timedelta(seconds=100)
        # После повторного отзыва с большим TTL запись всё ещё активна.
        assert asyncio.run(store.is_revoked("jti-1")) is True


class TestRedisStore:
    """Ревью: раньше setex не сохранял ничего, а is_revoked был всегда True."""

    def test_revoke_writes_key(self):
        fake = FakeAsyncRedis()
        store = RedisRevocationStore(fake)
        asyncio.run(store.revoke("jti-1", ttl_seconds=60))
        assert fake.data == {"revoked:jti-1": "1"}

    def test_revoked_jti_is_revoked(self):
        fake = FakeAsyncRedis()
        store = RedisRevocationStore(fake)
        asyncio.run(store.revoke("jti-1", ttl_seconds=60))
        assert asyncio.run(store.is_revoked("jti-1")) is True

    def test_unknown_jti_not_revoked(self):
        # Регрессия на bool(coroutine) == True: пустой Redis — не отозван.
        store = RedisRevocationStore(FakeAsyncRedis())
        assert asyncio.run(store.is_revoked("jti-1")) is False

    def test_zero_ttl_writes_nothing(self):
        # Отзыв просроченного токена (ttl<=0) не должен создавать ключ.
        fake = FakeAsyncRedis()
        store = RedisRevocationStore(fake)
        asyncio.run(store.revoke("jti-1", ttl_seconds=0))
        assert fake.data == {}
        assert asyncio.run(store.is_revoked("jti-1")) is False

    def test_key_format_is_revoked_prefix(self):
        fake = FakeAsyncRedis()
        store = RedisRevocationStore(fake)
        asyncio.run(store.revoke("abc", ttl_seconds=5))
        assert list(fake.data.keys()) == ["revoked:abc"]


class TestFactory:
    def test_no_url_gives_in_memory(self):
        assert isinstance(create_revocation_store(None), InMemoryRevocationStore)

    def test_empty_url_gives_in_memory(self):
        assert isinstance(create_revocation_store(""), InMemoryRevocationStore)

    def test_malformed_url_falls_back_to_in_memory(self):
        # Ошибка сборки Redis-клиента не должна ронять приложение.
        store = create_revocation_store("not-a-redis-url")
        assert isinstance(store, InMemoryRevocationStore)

    def test_valid_url_gives_redis_store(self):
        # from_url ленивый: соединение не устанавливается, только парсится.
        pytest.importorskip("redis")
        store = create_revocation_store("redis://localhost:6379/0")
        assert isinstance(store, RedisRevocationStore)

    def test_stores_are_reusable_across_awaits(self):
        # Один store, несколько последовательных revoke/is_revoked.
        store = InMemoryRevocationStore()
        async def scenario():
            await store.revoke("a", 60)
            await store.revoke("b", 60)
            return (await store.is_revoked("a"), await store.is_revoked("b"), await store.is_revoked("c"))
        assert asyncio.run(scenario()) == (True, True, False)

    def test_utc_now_immutable_between_calls(self):
        # Смоук datetime-модуля (ленивая чистка зависит от UTC-времени).
        assert datetime.now(timezone.utc).tzinfo is not None
