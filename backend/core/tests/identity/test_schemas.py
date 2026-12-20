"""Юнит-тесты схем и хеширования identity — политики из ревью."""
import re

import pytest
from pydantic import ValidationError

from app.modules.identity.schemas import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
)
from app.modules.identity.security import hash_password, verify_password


VALID = {
    "name": "Иван",
    "email": "ivan@example.com",
    "phone": "+79111234567",
    "password": "SuperPassword123",
    "role": "courier",
}


class TestEmailValidation:
    """Ревью: `if "@" not in v` пропускал user@domain — теперь строгий regex."""

    @pytest.mark.parametrize("email", [
        "user@example.com", "ivan.petrov@sub.domain.ru", "a@b.co",
    ])
    def test_valid_emails(self, email):
        req = RegisterRequest(**{**VALID, "email": email})
        assert req.email == email.lower()

    @pytest.mark.parametrize("email", [
        "user@domain",          # нет TLD — старый код пропускал это
        "user@domain.",         # пустой TLD
        "@example.com",         # пустая локальная часть
        "user@@example.com",    # два @
        "user@example.c",       # TLD из 1 символа
        "user example@x.com",   # пробел
        "plainstring",          # вообще без @
        "user@exa mple.com",    # пробел в домене
    ])
    def test_invalid_emails(self, email):
        with pytest.raises(ValidationError):
            RegisterRequest(**{**VALID, "email": email})

    def test_email_lowercased(self):
        req = RegisterRequest(**{**VALID, "email": "IVAN@Example.COM"})
        assert req.email == "ivan@example.com"


class TestPasswordPolicy:
    """Репорт Паши: сервер требовал 12, приложение и план — 8. Теперь дефолт
    8 + буквы и цифры (env PASSWORD_MIN_LENGTH может ужесточить, но
    validate_config не даст опуститься ниже 8)."""

    @pytest.mark.parametrize("password", [
        "SuperPassword123", "ПарольОтличный2026", "abcdefgh1234",
        "passw0rd",         # ровно 8 — нижняя граница теперь легальна
        "password123",      # 11 символов — отклонялось при минимуме 12
    ])
    def test_valid_passwords(self, password):
        req = RegisterRequest(**{**VALID, "password": password})
        assert req.password == password

    @pytest.mark.parametrize("password", [
        "short1",           # короче 8
        "secret7",          # ровно 7 — на один меньше нового минимума
        "onlyletters",      # нет цифр (11 символов)
        "12345678",         # нет букв (ровно 8)
    ])
    def test_invalid_passwords(self, password):
        with pytest.raises(ValidationError):
            RegisterRequest(**{**VALID, "password": password})


class TestOtherFields:
    def test_valid_register(self):
        req = RegisterRequest(**VALID)
        assert req.role == "courier"

    def test_bad_role_rejected(self):
        with pytest.raises(ValidationError):
            RegisterRequest(**{**VALID, "role": "superuser"})

    @pytest.mark.parametrize("phone", [
        "89111234567", "+7911123456", "+791112345678", "+7abc1234567",
    ])
    def test_bad_phone_rejected(self, phone):
        with pytest.raises(ValidationError):
            RegisterRequest(**{**VALID, "phone": phone})

    def test_login_minimal(self):
        req = LoginRequest(email="a@b.co", password="x")
        assert req.email == "a@b.co"


class TestTokenResponse:
    """Ревью: мобильный клиент ждёт expires_in (в мс)."""

    def test_token_response_fields(self):
        resp = TokenResponse(
            access_token="a", refresh_token="r",
            expires_in=900_000, refresh_expires_in=2_592_000_000,
        )
        assert resp.token_type == "bearer"
        assert resp.expires_in == 900_000
        assert resp.refresh_expires_in == 2_592_000_000

    def test_token_response_requires_expires_in(self):
        with pytest.raises(ValidationError):
            TokenResponse(access_token="a", refresh_token="r")


class TestPasswordHash:
    def test_hash_format_and_verify(self):
        stored = hash_password("SuperPassword123")
        scheme, iterations, salt, digest = stored.split("$", 3)
        assert scheme == "pbkdf2"
        assert int(iterations) >= 600_000  # OWASP
        assert verify_password("SuperPassword123", stored)

    def test_wrong_password_fails(self):
        stored = hash_password("SuperPassword123")
        assert verify_password("WrongPassword9", stored) is False

    def test_hash_is_salted_unique(self):
        assert hash_password("SuperPassword123") != hash_password("SuperPassword123")

    def test_garbage_hash_fails_closed(self):
        assert verify_password("x", "not-a-hash") is False
        assert verify_password("x", "pbkdf2$bad$salt$zz") is False
