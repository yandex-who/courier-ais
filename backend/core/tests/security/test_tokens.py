"""Юнит-тесты common.security: типы токенов, TTL, jti, courier_id claim.

Без БД — проверяем саму JWT-механику, исправленную по ревью:
- refresh-токен живёт свой полный TTL (раньше урезался до 24 часов);
- decode-функции проверяют typ: refresh не проходит как access и наоборот;
- у каждого токена есть уникальный jti (для отзыва при logout).
"""
import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from common.security import (
    DEFAULT_REFRESH_TTL_MINUTES,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
)

SECRET = "unit-test-secret-0123456789abcdef"


def _payload(token: str) -> dict:
    return jwt.decode(token, SECRET, algorithms=["HS256"])


class TestTokenTypes:
    def test_access_has_typ_access(self):
        token = create_access_token(1, "client", SECRET)
        assert _payload(token)["typ"] == "access"

    def test_refresh_has_typ_refresh(self):
        token = create_refresh_token(1, "client", SECRET)
        assert _payload(token)["typ"] == "refresh"

    def test_decode_access_rejects_refresh(self):
        refresh = create_refresh_token(1, "client", SECRET)
        with pytest.raises(TokenError, match="Wrong token type"):
            decode_access_token(refresh, SECRET)

    def test_decode_refresh_rejects_access(self):
        access = create_access_token(1, "client", SECRET)
        with pytest.raises(TokenError, match="Wrong token type"):
            decode_refresh_token(access, SECRET)

    def test_wrong_secret_rejected(self):
        token = create_access_token(1, "client", SECRET)
        with pytest.raises(TokenError):
            decode_access_token(token, "completely-different-secret")


class TestTtl:
    """Ревью: REFRESH_TTL_MINUTES в 30 дней урезался до потолка access-функции."""

    def test_refresh_lives_full_30_days(self):
        before = datetime.now(timezone.utc)
        token = create_refresh_token(1, "client", SECRET, ttl_minutes=24 * 60 * 30)
        payload = _payload(token)
        exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        iat = datetime.fromtimestamp(payload["iat"], tz=timezone.utc)
        # exp - iat ≈ 30 дней (с допуском на время выполнения).
        assert (exp - iat) >= timedelta(minutes=24 * 60 * 30 - 1)
        assert (exp - iat) <= timedelta(minutes=24 * 60 * 30 + 1)
        assert exp > before + timedelta(days=29)

    def test_access_default_ttl_is_short(self):
        token = create_access_token(1, "client", SECRET)
        payload = _payload(token)
        exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        iat = datetime.fromtimestamp(payload["iat"], tz=timezone.utc)
        assert (exp - iat) <= timedelta(minutes=16)

    def test_expired_token_rejected(self):
        # Токен с exp в прошлом: PyJWT обязан отклонить.
        now = datetime.now(timezone.utc)
        payload = {
            "sub": "1", "role": "client", "typ": "access",
            "iat": now - timedelta(hours=2), "exp": now - timedelta(hours=1),
        }
        stale = jwt.encode(payload, SECRET, algorithm="HS256")
        with pytest.raises(TokenError):
            decode_access_token(stale, SECRET)

    def test_default_refresh_ttl_constant(self):
        assert DEFAULT_REFRESH_TTL_MINUTES == 24 * 60 * 30


class TestJtiAndClaims:
    def test_every_token_has_unique_jti(self):
        t1 = create_access_token(1, "client", SECRET)
        t2 = create_access_token(1, "client", SECRET)
        j1, j2 = _payload(t1)["jti"], _payload(t2)["jti"]
        assert j1 and j2 and j1 != j2

    def test_token_data_contains_jti(self):
        token = create_access_token(7, "courier", SECRET)
        data = decode_access_token(token, SECRET)
        assert data.jti == _payload(token)["jti"]

    def test_courier_id_claim_present_when_given(self):
        token = create_access_token(7, "courier", SECRET, courier_id=42)
        payload = _payload(token)
        assert payload["courier_id"] == 42
        data = decode_access_token(token, SECRET)
        assert data.courier_id == 42

    def test_courier_id_claim_absent_by_default(self):
        token = create_access_token(7, "courier", SECRET)
        assert "courier_id" not in _payload(token)
        assert decode_access_token(token, SECRET).courier_id is None

    def test_token_data_expires_at(self):
        token = create_access_token(1, "client", SECRET)
        data = decode_access_token(token, SECRET)
        payload = _payload(token)
        assert data.expires_at == datetime.fromtimestamp(
            payload["exp"], tz=timezone.utc
        )

    def test_malformed_payload_rejected(self):
        # Токен без sub/role — битый payload.
        now = datetime.now(timezone.utc)
        payload = {"typ": "access", "iat": now, "exp": now + timedelta(minutes=5)}
        broken = jwt.encode(payload, SECRET, algorithm="HS256")
        with pytest.raises(TokenError, match="Malformed"):
            decode_access_token(broken, SECRET)
