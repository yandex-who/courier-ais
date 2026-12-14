"""Pydantic схемы для модуля identity."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class RegisterRequest(BaseModel):
    """Регистрация нового пользователя."""
    name: str = Field(..., min_length=1, max_length=100, examples=["Иван"])
    email: str = Field(..., examples=["user@example.com"])
    phone: str = Field(..., max_length=20, examples=["+79111234567"])
    password: str = Field(..., min_length=6, examples=["password123"])
    role: str = Field(default="client", examples=["client", "courier", "admin"])

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if "@" not in v:
            raise ValueError("Invalid email format")
        return v.lower()

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        # +7 и ещё 10 цифр — как Recipient.phone в orders.schemas.
        if not v.startswith("+7") or len(v) != 12 or not v[2:].isdigit():
            raise ValueError("phone must be +7 followed by 10 digits")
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
    password: str = Field(..., examples=["password123"])


class TokenResponse(BaseModel):
    """Ответ с токенами."""
    access_token: str
    refresh_token: str
    token_type: str = Field(default="bearer")


class MeResponse(BaseModel):
    """Профиль текущего пользователя."""
    id: int = Field(..., examples=[1])
    name: str = Field(..., examples=["Иван"])
    email: str = Field(..., examples=["user@example.com"])
    phone: str = Field(..., examples=["+79111234567"])
    role: str = Field(..., examples=["courier"])


class RefreshRequest(BaseModel):
    """Обновление токена."""
    refresh_token: str = Field(..., examples=["refresh_token_abc123"])


class HTTPValidationError(BaseModel):
    """Валидация ошибки."""
    detail: list[dict] = Field(..., examples=[{"loc": ["body", "email"], "msg": "invalid email", "type": "value_error"}])
