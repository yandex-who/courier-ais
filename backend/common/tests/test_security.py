import time

import pytest

from common.enums import Role
from common.security import (
    MAX_TTL_MINUTES, TokenError, create_access_token, decode_access_token, generate_api_key, hash_api_key,
)

SECRET = "test-secret-test-secret-test-secret-1234"


def test_token_roundtrip():
    token = create_access_token(42, Role.COURIER, SECRET)
    data = decode_access_token(token, SECRET)
    assert data.user_id == 42 and data.role is Role.COURIER
    assert data.courier_id is None


def test_courier_id_claim_roundtrip():
    token = create_access_token(501, Role.COURIER, SECRET, courier_id=42)
    data = decode_access_token(token, SECRET)
    assert data.user_id == 501 and data.courier_id == 42


def test_ttl_is_capped_at_24h():
    token = create_access_token(1, Role.ADMIN, SECRET, ttl_minutes=10_000)
    data = decode_access_token(token, SECRET)
    left = data.expires_at.timestamp() - time.time()
    assert left <= MAX_TTL_MINUTES * 60 + 5


def test_wrong_secret_rejected():
    token = create_access_token(1, Role.CLIENT, SECRET)
    with pytest.raises(TokenError):
        decode_access_token(token, "other-secret-other-secret-other-secret-00")


def test_expired_token_rejected():
    token = create_access_token(1, Role.CLIENT, SECRET, ttl_minutes=-1)
    with pytest.raises(TokenError):
        decode_access_token(token, SECRET)


def test_api_key_hash():
    key = generate_api_key(test=True)
    assert key.startswith("ck_test_")
    assert len(hash_api_key(key)) == 64 and hash_api_key(key) == hash_api_key(key)
    assert generate_api_key(test=False).startswith("ck_live_")
