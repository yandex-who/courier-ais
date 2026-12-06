"""
Pydantic-схемы модуля identity (аутентификация и доступ).

Role берём из common.enums. ID — int.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from common.enums import Role


class RegisterRequest(BaseModel):
    """Регистрация нового пользователя (клиент или курьер)."""
    name: str = Field(..., min_length=1, max_length=100, examples=["Иван Иванов"])
    email: str = Field(..., examples=["ivan@example.com"])
    phone: str = Field(..., examples=["+79111234567"])
    password: str = Field(..., min_length=8, max_length=128, examples=["strong-password"])
    role: Role = Field(Role.CLIENT, examples=[Role.CLIENT])

    @field_validator("phone")
    @classmethod
    def _phone_format(cls, v: str) -> str:
        if not v.startswith("+7") or len(v) != 12 or not v[2:].isdigit():
            raise ValueError("phone must be +7 followed by 10 digits")
        return v


class LoginRequest(BaseModel):
    """Вход в систему по email + пароль."""
    email: str = Field(..., examples=["ivan@example.com"])
    password: str = Field(..., examples=["strong-password"])


class TokenResponse(BaseModel):
    """Пара токенов JWT."""
    access_token: str = Field(..., examples=["eyJhbGciOi..."])
    refresh_token: str = Field(..., examples=["eyJhbGciOi..."])
    token_type: str = Field("bearer", examples=["bearer"])
    expires_in: int = Field(900, examples=[900])


class RefreshRequest(BaseModel):
    """Обновление access-токена."""
    refresh_token: str = Field(..., examples=["eyJhbGciOi..."])


class MeResponse(BaseModel):
    """Текущий пользователь."""
    id: int = Field(..., examples=[1])
    name: str = Field(..., examples=["Иван Иванов"])
    email: str = Field(..., examples=["ivan@example.com"])
    phone: str = Field(..., examples=["+79111234567"])
    role: Role = Field(..., examples=[Role.CLIENT])
    status: str = Field(..., examples=["active"])
    created_at: datetime
