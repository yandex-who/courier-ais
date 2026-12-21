"""app.config — конфигурация сервиса core с fail-fast проверками.

Правило (из ревью): секрет JWT не имеет дефолтного значения. Переменная
окружения JWT_SECRET обязательна; при её отсутствии приложение обязано
упасть на старте с понятной ошибкой, а не запускаться с известным всему
миру секретом, которым можно подделать любой токен.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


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

# Минимальная длина пароля. Дефолт — 8, как в приложении и плане (репорт
# Паши: сервер требовал 12 и отклонял пароли, которые мобильная zod-схема
# считает валидными). env может ужесточить; ниже 8 нельзя — validate_config
# не даст стартовать (OWASP Authentication Cheat Sheet: 8).
PASSWORD_MIN_LENGTH: int = int(os.environ.get("PASSWORD_MIN_LENGTH", 8))


# --- RabbitMQ (OutboxRelay) ----------------------------------------------

# Публикация событий из outbox в delivery.events (common.messaging). Не
# обязателен: без него релей не запускается (события копятся в outbox_events
# и уйдут при следующем старте с настроенным брокером) — сервис работает.
RABBITMQ_URL: str | None = os.environ.get("RABBITMQ_URL") or None


# --- M5: пороги «проблемных заказов» (задача 13 плана) -----------------

# «Создан» дольше PROBLEM_CREATED_MINUTES без курьера — проблемный заказ
# (план: 15 минут). Проверка «нет свежего гео курьера» порога не имеет:
# свежесть определяет tracking (TTL 60–120 с у tracking:pos:{id}) —
# «свежей точки нет» и есть «> 10 минут не выходил в эфир».
PROBLEM_CREATED_MINUTES: int = int(os.environ.get("PROBLEM_CREATED_MINUTES", "15"))


# --- M4: партнёрская интеграция -----------------------------------------

# Лимит запросов партнёра: ≈100 req/мин (задача 14). Счётчик в Redis
# (fixed window); без Redis — in-memory fallback (один инстанс core,
# локальная разработка), как у RevocationStore. Недоступность Redis ПО
# ХОДУ работы тоже деградирует в memory (ревью PR: 500-х не должно быть).
PARTNER_RATE_LIMIT: int = int(os.environ.get("PARTNER_RATE_LIMIT", "100"))
# Окно лимита в секундах: 60 с — «в минуту».
PARTNER_RATE_WINDOW_SECONDS: int = int(os.environ.get("PARTNER_RATE_WINDOW_SECONDS", "60"))
# Redis для счётчиков партнёров. Не обязателен: не задан — используется
# REVOCATION_REDIS_URL, а если и его нет — in-memory.
PARTNER_REDIS_URL: str | None = os.environ.get("PARTNER_REDIS_URL") or None
# Throttling открытой регистрации (ревью PR: ручка была вообще без
# ограничений). Общий счётчик на процесс, 10 заявок/мин — от автопролива;
# содержательный спам-контроль остаётся за модерацией (approve/reject).
PARTNER_REGISTER_RATE_LIMIT: int = int(os.environ.get("PARTNER_REGISTER_RATE_LIMIT", "10"))


# --- M6: ограничение периода отчётов -------------------------------------

# Отчёт/CSV за период длиннее REPORTS_MAX_PERIOD_DAYS — 422: выгрузка
# «за всё» не должна вешать БД и браузер (админ может разбить на куски).
REPORTS_MAX_PERIOD_DAYS: int = int(os.environ.get("REPORTS_MAX_PERIOD_DAYS", "366"))


# --- Тарифы стоимости заказа (M3: база + за км × коэф. размера) -----------

@dataclass(frozen=True)
class PriceSettings:
    """Тарифы стоимости заказа. Значения по умолчанию — стартовые, меняются
    env-ом без правки кода; цена нигде не хранится и всегда пересчитывается
    на лету из адресов и посылки (см. app/modules/orders/pricing.py)."""

    base_rub: float
    per_km_rub: float
    size_coef_s: float
    size_coef_m: float
    size_coef_l: float


def _price_settings() -> PriceSettings:
    try:
        return PriceSettings(
            base_rub=float(os.environ.get("ORDER_PRICE_BASE_RUB", "199")),
            per_km_rub=float(os.environ.get("ORDER_PRICE_PER_KM_RUB", "15")),
            size_coef_s=float(os.environ.get("ORDER_SIZE_COEF_S", "1.0")),
            size_coef_m=float(os.environ.get("ORDER_SIZE_COEF_M", "1.3")),
            size_coef_l=float(os.environ.get("ORDER_SIZE_COEF_L", "1.6")),
        )
    except ValueError as e:
        raise ConfigError(
            f"ORDER_PRICE_* / ORDER_SIZE_COEF_* must be numbers ({e})"
        ) from e


PRICE_SETTINGS: PriceSettings = _price_settings()


def validate_config() -> None:
    """Fail-fast проверка конфигурации при старте (вызывается из app.main)."""
    if ACCESS_TTL_MINUTES <= 0 or REFRESH_TTL_MINUTES <= 0:
        raise ConfigError("ACCESS_TTL_MINUTES and REFRESH_TTL_MINUTES must be positive")
    if REFRESH_TTL_MINUTES < ACCESS_TTL_MINUTES:
        raise ConfigError("REFRESH_TTL_MINUTES must be >= ACCESS_TTL_MINUTES")
    if PASSWORD_MIN_LENGTH < 8:
        raise ConfigError("PASSWORD_MIN_LENGTH must be >= 8 (OWASP minimum)")
    if PROBLEM_CREATED_MINUTES < 1:
        raise ConfigError("PROBLEM_CREATED_MINUTES must be >= 1")
    if REPORTS_MAX_PERIOD_DAYS < 1:
        raise ConfigError("REPORTS_MAX_PERIOD_DAYS must be >= 1")
    if PARTNER_RATE_LIMIT < 1:
        raise ConfigError("PARTNER_RATE_LIMIT must be >= 1")
    if PARTNER_RATE_WINDOW_SECONDS < 1:
        raise ConfigError("PARTNER_RATE_WINDOW_SECONDS must be >= 1")
    if PARTNER_REGISTER_RATE_LIMIT < 1:
        raise ConfigError("PARTNER_REGISTER_RATE_LIMIT must be >= 1")
    _validate_price_settings()


def _validate_price_settings() -> None:
    """Тарифы должны быть неотрицательными, коэффициенты — положительными.
    Цена с нулевой базой и нулевым тарифом за км допустима (промо-режим),
    а нулевой/отрицательный коэффициент размера ломает формулу."""
    p = PRICE_SETTINGS
    if p.base_rub < 0 or p.per_km_rub < 0:
        raise ConfigError("ORDER_PRICE_BASE_RUB and ORDER_PRICE_PER_KM_RUB must be >= 0")
    if p.size_coef_s <= 0 or p.size_coef_m <= 0 or p.size_coef_l <= 0:
        raise ConfigError("ORDER_SIZE_COEF_* must be positive")

