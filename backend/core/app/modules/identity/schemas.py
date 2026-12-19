"""Pydantic схемы для модуля identity."""
from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.config import PASSWORD_MIN_LENGTH

# RFC-подобная проверка без зависимости email-validator (ревью: прежний
# `if "@" not in v` пропускал некорректные адреса вроде `user@domain`).
# Требуем: локальная часть @ домен с точкой и TLD ≥ 2 символов.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


class RegisterRequest(BaseModel):
    """Регистрация нового пользователя."""
    name: str = Field(..., min_length=1, max_length=100, examples=["Иван"])
    email: str = Field(..., examples=["user@example.com"])
    phone: str = Field(..., max_length=20, examples=["+79111234567"])
    password: str = Field(
        ...,
        examples=["SuperPassword123"],
        description="Минимум 8 символов (env PASSWORD_MIN_LENGTH), буквы и цифры",
    )
    role: str = Field(default="client", examples=["client", "courier", "admin"])

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        """Строгий формат local@domain.tld; приводит к нижнему регистру."""
        if not _EMAIL_RE.fullmatch(v):
            raise ValueError("Invalid email format (expected local@domain.tld)")
        return v.lower()

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        # +7 и ещё 10 цифр — как Recipient.phone в orders.schemas.
        if not v.startswith("+7") or len(v) != 12 or not v[2:].isdigit():
            raise ValueError("phone must be +7 followed by 10 digits")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        """Минимум 8 символов (env PASSWORD_MIN_LENGTH), буквы и цифры.

        Репорт Паши: сервер требовал 12 при 8 в приложении и плане — дефолт
        снижен до 8; env может ужесточить, validate_config не даст ниже 8."""
        if len(v) < PASSWORD_MIN_LENGTH:
            raise ValueError(
                f"Password must be at least {PASSWORD_MIN_LENGTH} characters long"
            )
        if not re.search(r"[A-Za-zА-Яа-я]", v) or not re.search(r"\d", v):
            raise ValueError("Password must contain letters and digits")
        return v

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        allowed = {"client", "courier", "admin"}
        if v not in allowed:
            raise ValueError(f"role must be one of {sorted(allowed)}")
        return v


class LoginRequest(BaseModel):
    """Вход в систему."""
    email: str = Field(..., examples=["user@example.com"])
    password: str = Field(..., min_length=1, examples=["SuperPassword123"])

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        # Регистрация приводит email к нижнему регистру, а поиск в БД —
        # точный: логин обязан нормализовать так же, иначе пользователь,
        # зарегистрировавшийся как Ivan@Example.COM, не сможет войти
        # с тем же написанием (ревью: 401 Invalid credentials).
        return v.strip().lower()


class TokenResponse(BaseModel):
    """Ответ с токенами.

    expires_in — срок жизни access-токена в МИЛЛИСЕКУНДАХ (ревью: мобильный
    клиент ожидает это поле, чтобы отслеживать протухание и вовремя звать
    /refresh; в мобилках общепринято считать в мс).
    refresh_expires_in — то же для refresh-токена.
    """
    access_token: str
    refresh_token: str
    token_type: str = Field(default="bearer")
    expires_in: int = Field(
        ..., ge=0, examples=[900_000], description="Срок жизни access-токена, мс"
    )
    refresh_expires_in: int = Field(
        ..., ge=0, examples=[2_592_000_000], description="Срок жизни refresh-токена, мс"
    )


class MeResponse(BaseModel):
    """Профиль текущего пользователя.

    status и created_at добавлены по ревью: UI проверяет
    `user.status !== "active"` (заблокированные пользователи) и показывает
    дату регистрации (created_at).
    """
    id: int = Field(..., examples=[1])
    name: str = Field(..., examples=["Иван"])
    email: str = Field(..., examples=["user@example.com"])
    phone: str = Field(..., examples=["+79111234567"])
    role: str = Field(..., examples=["courier"])
    status: str = Field(..., examples=["active"])
    created_at: datetime


class RefreshRequest(BaseModel):
    """Обновление токена."""
    refresh_token: str = Field(..., examples=["refresh_token_abc123"])


class LogoutRequest(BaseModel):
    """Выход: отзываем предъявленный refresh-токен (и его jti запоминаем
    до истечения срока его жизни)."""
    refresh_token: str = Field(..., examples=["refresh_token_abc123"])


class LogoutResponse(BaseModel):
    """Подтверждение выхода."""
    revoked: bool = Field(..., examples=[True])
    detail: str = Field(default="Logged out", examples=["Logged out"])


class HTTPValidationError(BaseModel):
    """Валидация ошибки."""
    detail: list[dict] = Field(..., examples=[{"loc": ["body", "email"], "msg": "invalid email", "type": "value_error"}])


class UserContactsResponse(BaseModel):
    """Контакты пользователя для notify (GET /internal/users/{id}/contacts).

    device_token — push-токен устройства. Пока колонки в users нет, ручка
    отдаёт None: push-строки пропускаются, e-mail продолжает работать
    (требование notify: null — штатный ответ, не ошибка).
    """
    email: str | None = None
    device_token: str | None = None
