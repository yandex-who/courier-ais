"""app.config — конфигурация сервиса core с fail-fast проверками.

Правило (из ревью): секрет JWT не имеет дефолтного значения. Переменная
окружения JWT_SECRET обязательна; при её отсутствии приложение обязано
упасть на старте с понятной ошибкой, а не запускаться с известным всему
миру секретом, которым можно подделать любой токен.
"""
from __future__ import annotations

import os


class ConfigError(RuntimeError):
    """Ошибка конфигурации — сервис не должен стартовать с такими настройками."""


def _require(name: str, min_length: int = 0) -> str:
    """Обязательная переменная окружения. ConfigError, если не задана."""
    value = os.environ.get(name, "")
    if not value:
        raise ConfigError(
            f"Required environment variable {name} is not set. "
            "Set it in .env / compose environment and restart the service."
        )
    if min_length and len(value) < min_length:
        raise ConfigError(
            f"Environment variable {name} is too short "
            f"({len(value)} chars, minimum {min_length}). "
            "Use a long random secret (e.g. `openssl rand -hex 32`)."
        )
    return value


# --- JWT ---------------------------------------------------------------

# Обязательный секрет подписи JWT. Без него сервис не стартует.
# Минимум 32 символа: короткий секрет неустойчив к перебору HS256.
JWT_SECRET: str = _require("JWT_SECRET", min_length=32)

# TTL токенов. Дефолты соответствуют рекомендациям OWASP:
# access — 15 минут, refresh — 30 дней. Обе величины настраиваются env-ом.
ACCESS_TTL_MINUTES: int = int(os.environ.get("ACCESS_TTL_MINUTES", 15))
REFRESH_TTL_MINUTES: int = int(os.environ.get("REFRESH_TTL_MINUTES", 24 * 60 * 30))

# Redis для хранилища отозванных токенов (logout). Не обязателен:
# без него используется in-memory store (один инстанс / локальная разработка).
# В проде с несколькими репликами core REDIS_URL обязателен.
REVOCATION_REDIS_URL: str | None = os.environ.get("REVOCATION_REDIS_URL") or None


# --- Пароли ---------------------------------------------------------------

# Минимальная длина пароля (OWASP Authentication Cheat Sheet: 8, мы строже — 12).
PASSWORD_MIN_LENGTH: int = int(os.environ.get("PASSWORD_MIN_LENGTH", 12))


def validate_config() -> None:
    """Fail-fast проверка конфигурации при старте (вызывается из app.main)."""
    if ACCESS_TTL_MINUTES <= 0 or REFRESH_TTL_MINUTES <= 0:
        raise ConfigError("ACCESS_TTL_MINUTES and REFRESH_TTL_MINUTES must be positive")
    if REFRESH_TTL_MINUTES < ACCESS_TTL_MINUTES:
        raise ConfigError("REFRESH_TTL_MINUTES must be >= ACCESS_TTL_MINUTES")
    if PASSWORD_MIN_LENGTH < 8:
        raise ConfigError("PASSWORD_MIN_LENGTH must be >= 8 (OWASP minimum)")
