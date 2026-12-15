"""Юнит-тесты common.revocation (in-memory store) — механика logout.

Контракт хранилища асинхронный (ревью: клиент создаётся через
redis.asyncio, поэтому revoke/is_revoked — корутины; синхронная версия
молча не сохраняла отзыв, а bool(coroutine) объявлял любой токен
отозванным). Тесты синхронные, корутины запускаются через asyncio.run().
"""
import asyncio
from datetime import timedelta

from common.revocation import InMemoryRevocationStore


class TestInMemoryRevocation:
    def test_fresh_jti_not_revoked(self):
        store = InMemoryRevocationStore()
        assert asyncio.run(store.is_revoked("abc")) is False

    def test_revoke_makes_jti_revoked(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("abc", ttl_seconds=3600))
        assert asyncio.run(store.is_revoked("abc")) is True

    def test_revocation_expires_after_ttl(self):
        """Отзыв живёт ровно до конца TTL токена, дальше запись чистится."""
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("abc", ttl_seconds=1))
        assert asyncio.run(store.is_revoked("abc")) is True
        # Имитируем истечение: в словаре хранится момент «до которого отозван».
        store._revoked["abc"] -= timedelta(seconds=2)
        assert asyncio.run(store.is_revoked("abc")) is False

    def test_other_jti_unaffected(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("abc", ttl_seconds=60))
        assert asyncio.run(store.is_revoked("xyz")) is False

    def test_double_revoke_idempotent(self):
        store = InMemoryRevocationStore()
        asyncio.run(store.revoke("abc", ttl_seconds=60))
        asyncio.run(store.revoke("abc", ttl_seconds=60))
        assert asyncio.run(store.is_revoked("abc")) is True
