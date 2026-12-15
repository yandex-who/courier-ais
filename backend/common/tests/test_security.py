"""Юнит-тесты общего пакета common.security (выпуск/проверка JWT, HS256).

Контракт v3 (исправления по ревью):
- два типа токенов: access (typ=access) и refresh (typ=refresh);
- у refresh-токена свой TTL без потолка: константы MAX_TTL_MINUTES больше
  нет — 30 дней живут 30 дней (раньше refresh молча урезался до потолка
  access-функции);
- decode-функции строгие к типу: refresh не проходит как access и наоборот;
- у каждого токена уникальный jti — по нему logout инвалидирует конкретный
  токен;
- courier_id кладётся в payload опционально (id профиля в core.couriers).

Файл запускается в CI отдельной джобой без dev-зависимостей
(`uv run --frozen --no-dev --with pytest pytest ../common/tests`), поэтому
все тесты синхронные, без БД/сети и без фикстур окружения.
"""
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from common.security import (
    DEFAULT_ACCESS_TTL_MINUTES,
    DEFAULT_REFRESH_TTL_MINUTES,
    TYPE_ACCESS,
    TYPE_REFRESH,
    TokenData,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
)

# >= 32 байт: PyJWT (>= 2.15) предупреждает о коротких HMAC-ключах.
SECRET = "unit-test-secret-0123456789abcdef"
WRONG_SECRET = "another-unit-test-secret-0123456789"


def _payload(token: str) -> dict:
    """Payload валидного токена (проверяется только подпись)."""
    return jwt.decode(token, SECRET, algorithms=["HS256"])


class TestContractConstants:
    """Дефолты TTL зафиксированы контрактом (в core переопределяются из env)."""

    def test_access_default_is_15_minutes(self):
        assert DEFAULT_ACCESS_TTL_MINUTES == 15

    def test_refresh_default_is_30_days(self):
        assert DEFAULT_REFRESH_TTL_MINUTES == 24 * 60 * 30

    def test_type_markers(self):
        assert TYPE_ACCESS == "access"
        assert TYPE_REFRESH == "refresh"


class TestTokenTypeClaims:
    def test_access_token_has_typ_access(self):
        token = create_access_token(1, "client", SECRET)
        assert _payload(token)["typ"] == TYPE_ACCESS

    def test_refresh_token_has_typ_refresh(self):
        token = create_refresh_token(1, "client", SECRET)
        assert _payload(token)["typ"] == TYPE_REFRESH


class TestTtlNoCap:
    """Ревью: refresh-токен на 30 дней урезался до 24 часов. Потолка больше нет."""

    def test_refresh_lives_requested_full_ttl(self):
        token = create_refresh_token(1, "client", SECRET, ttl_minutes=24 * 60 * 30)
        payload = _payload(token)
        exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        iat = datetime.fromtimestamp(payload["iat"], tz=timezone.utc)
        # Полные 30 дней (допуск ±1 минута на время выполнения).
        assert (exp - iat) >= timedelta(minutes=24 * 60 * 30 - 1)
        assert (exp - iat) <= timedelta(minutes=24 * 60 * 30 + 1)

    def test_refresh_default_ttl_is_30_days(self):
        token = create_refresh_token(1, "client", SECRET)
        payload = _payload(token)
        exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        iat = datetime.fromtimestamp(payload["iat"], tz=timezone.utc)
        assert (exp - iat) >= timedelta(minutes=DEFAULT_REFRESH_TTL_MINUTES - 1)
        assert (exp - iat) <= timedelta(minutes=DEFAULT_REFRESH_TTL_MINUTES + 1)

    def test_access_default_ttl_is_short(self):
        token = create_access_token(1, "client", SECRET)
        payload = _payload(token)
        exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        iat = datetime.fromtimestamp(payload["iat"], tz=timezone.utc)
        assert (exp - iat) <= timedelta(minutes=DEFAULT_ACCESS_TTL_MINUTES + 1)


class TestStrictTypeChecks:
    """Refresh-токеном нельзя ходить по API, access-токеном нельзя обновляться."""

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
            decode_access_token(token, WRONG_SECRET)

    def test_expired_token_rejected(self):
        now = datetime.now(timezone.utc)
        payload = {
            "sub": "1",
            "role": "client",
            "typ": TYPE_ACCESS,
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        }
        expired = jwt.encode(payload, SECRET, algorithm="HS256")
        with pytest.raises(TokenError):
            decode_access_token(expired, SECRET)

    def test_malformed_sub_rejected(self):
        now = datetime.now(timezone.utc)
        payload = {
            "sub": "not-a-number",
            "role": "client",
            "typ": TYPE_ACCESS,
            "iat": now,
            "exp": now + timedelta(minutes=15),
        }
        token = jwt.encode(payload, SECRET, algorithm="HS256")
        with pytest.raises(TokenError, match="Malformed"):
            decode_access_token(token, SECRET)

    def test_missing_role_rejected(self):
        now = datetime.now(timezone.utc)
        payload = {
            "sub": "1",
            "typ": TYPE_ACCESS,
            "iat": now,
            "exp": now + timedelta(minutes=15),
        }
        token = jwt.encode(payload, SECRET, algorithm="HS256")
        with pytest.raises(TokenError, match="Malformed"):
            decode_access_token(token, SECRET)

    def test_legacy_token_without_typ_decodes_as_access(self):
        # Старые токены (до разделения типов) без typ остаются валидными access.
        now = datetime.now(timezone.utc)
        payload = {"sub": "1", "role": "client", "iat": now, "exp": now + timedelta(minutes=15)}
        token = jwt.encode(payload, SECRET, algorithm="HS256")
        data = decode_access_token(token, SECRET)
        assert data.typ == TYPE_ACCESS


class TestJti:
    """jti — уникальный id токена: по нему logout отзывает конкретный токен."""

    def test_every_token_has_jti(self):
        token = create_access_token(1, "client", SECRET)
        assert _payload(token)["jti"]

    def test_jti_unique_across_tokens(self):
        first = create_access_token(1, "client", SECRET)
        second = create_access_token(1, "client", SECRET)
        assert _payload(first)["jti"] != _payload(second)["jti"]

    def test_jti_survives_decode_roundtrip(self):
        token = create_refresh_token(1, "client", SECRET)
        data = decode_refresh_token(token, SECRET)
        assert data.jti == _payload(token)["jti"]


class TestCourierIdAndRole:
    def test_courier_id_claim_present_when_given(self):
        token = create_access_token(7, "courier", SECRET, courier_id=42)
        assert _payload(token)["courier_id"] == 42

    def test_courier_id_absent_by_default(self):
        token = create_access_token(7, "courier", SECRET)
        assert "courier_id" not in _payload(token)

    def test_role_serialized_to_plain_value(self):
        # role может приходить enum-ом: в payload обязана попасть строка.
        class _Role:
            value = "courier"

        token = create_access_token(7, _Role(), SECRET)
        assert _payload(token)["role"] == "courier"


class TestTokenDataRoundtrip:
    def test_decode_access_returns_token_data(self):
        token = create_access_token(5, "client", SECRET, courier_id=11)
        data = decode_access_token(token, SECRET)
        assert isinstance(data, TokenData)
        assert data.user_id == 5
        assert data.role == "client"
        assert data.typ == TYPE_ACCESS
        assert data.courier_id == 11
        assert data.expires_at is not None
        assert data.expires_at > datetime.now(timezone.utc)

    def test_decode_refresh_returns_token_data(self):
        token = create_refresh_token(5, "client", SECRET)
        data = decode_refresh_token(token, SECRET)
        assert data.typ == TYPE_REFRESH
        assert data.courier_id is None
