"""Юнит-тесты common.revocation: отзыв refresh-токенов по jti (logout).

Контракт хранилища: revoke(jti, ttl_seconds) / is_revoked(jti). Ключ живёт
ровно до exp токена — дольше отзыв не нужен. InMemory-вариант чистит
протухшие записи лениво, при следующем is_revoked.
"""
from datetime import datetime, timedelta, timezone

import pytest

from common.revocation import (
    InMemoryRevocationStore,
    RedisRevocationStore,
    RevocationStore,
    create_revocation_store,
)


class TestInMemoryStore:
    def test_unknown_jti_not_revoked(self):
        store = InMemoryRevocationStore()
        assert store.is_revoked("missing") is False

    def test_revoke_then_is_revoked(self):
        store = InMemoryRevocationStore()
        store.revoke("jti-1", ttl_seconds=60)
        assert store.is_revoked("jti-1") is True

    def test_other_jti_unaffected(self):
        store = InMemoryRevocationStore()
        store.revoke("jti-1", ttl_seconds=60)
        assert store.is_revoked("jti-2") is False

    def test_revocation_expires_after_ttl(self):
        store = InMemoryRevocationStore()
        store.revoke("jti-1", ttl_seconds=10)
        # Переводим время хранения на 11 секунд вперёд.
        store._revoked["jti-1"] -= timedelta(seconds=11)
        assert store.is_revoked("jti-1") is False

    def test_expired_entry_lazily_removed(self):
        store = InMemoryRevocationStore()
        store.revoke("jti-1", ttl_seconds=10)
        store._revoked["jti-1"] -= timedelta(seconds=11)
        store.is_revoked("jti-1")
        # Ленивая чистка: протухшая запись удаляется из словаря.
        assert "jti-1" not in store._revoked

    def test_re_revoke_extends_window(self):
        store = InMemoryRevocationStore()
        store.revoke("jti-1", ttl_seconds=10)
        store.revoke("jti-1", ttl_seconds=3600)
        store._revoked["jti-1"] -= timedelta(seconds=100)
        # После повторного отзыва с большим TTL запись всё ещё активна.
        assert store.is_revoked("jti-1") is True


class TestStoreContract:
    def test_in_memory_implements_contract(self):
        assert isinstance(InMemoryRevocationStore(), RevocationStore)

    def test_redis_store_implements_contract(self):
        # Сам класс не требует соединения: Redis-клиент ленивый.
        assert issubclass(RedisRevocationStore, RevocationStore)


class TestFactory:
    def test_no_url_gives_in_memory(self):
        assert isinstance(create_revocation_store(None), InMemoryRevocationStore)

    def test_empty_url_gives_in_memory(self):
        assert isinstance(create_revocation_store(""), InMemoryRevocationStore)

    def test_malformed_url_falls_back_to_in_memory(self):
        # Ошибка сборки Redis-клиента не должна ронять приложение:
        # fail-safe в сторону доступности (сам logout при недоступном
        # Redis отклоняет токен — см. app/modules/identity).
        store = create_revocation_store("not-a-redis-url")
        assert isinstance(store, InMemoryRevocationStore)

    def test_valid_url_gives_redis_store(self):
        # from_url ленивый: соединение не устанавливается, только парсится.
        pytest.importorskip("redis")
        store = create_revocation_store("redis://localhost:6379/0")
        assert isinstance(store, RedisRevocationStore)
