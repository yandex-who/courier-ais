"""Юнит-тесты common.revocation (in-memory store) — механика logout."""
from datetime import timedelta

from common.revocation import InMemoryRevocationStore


class TestInMemoryRevocation:
    def test_fresh_jti_not_revoked(self):
        store = InMemoryRevocationStore()
        assert store.is_revoked("abc") is False

    def test_revoke_makes_jti_revoked(self):
        store = InMemoryRevocationStore()
        store.revoke("abc", ttl_seconds=3600)
        assert store.is_revoked("abc") is True

    def test_revocation_expires_after_ttl(self):
        """Отзыв живёт ровно до конца TTL токена, дальше запись чистится."""
        store = InMemoryRevocationStore()
        store.revoke("abc", ttl_seconds=1)
        assert store.is_revoked("abc") is True
        # Имитируем истечение: в словаре хранится момент «до которого отозван».
        store._revoked["abc"] -= timedelta(seconds=2)
        assert store.is_revoked("abc") is False

    def test_other_jti_unaffected(self):
        store = InMemoryRevocationStore()
        store.revoke("abc", ttl_seconds=60)
        assert store.is_revoked("xyz") is False

    def test_double_revoke_idempotent(self):
        store = InMemoryRevocationStore()
        store.revoke("abc", ttl_seconds=60)
        store.revoke("abc", ttl_seconds=60)
        assert store.is_revoked("abc") is True
