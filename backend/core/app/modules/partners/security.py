"""
Генерация и хэширование партнёрских ключей (M4, задачи 14–15).

Формат ключа: `pk_<env>_<32 hex>` — префикс `pk_test`/`pk_live` позволяет
определить тип ключа по виду (как у Stripe): тестовый ключ создаёт
is_test-заказы (НЭ8 — не назначаются курьерам, не попадают в отчёты),
рабочий — обычные. env в ключе дублирует статус партнёра: у pending-
партнёра до одобрения только тестовый ключ, approve партнёра выдаёт
рабочий (переключение «Тестовый → Рабочий» в админке — см. admin).

api_key в БД — sha256-hex ключа (миграция 0003): сам ключ показывается
партнёру ровно один раз (при регистрации/перевыпуске) и больше нигде не
хранится. sha256 без соли: ключ — 128-битное случайное число, перебор
бессмыслен (в отличие от пароля человека), а отсутствие соли позволяет
искать дубликаты по уникальному индексу uq_partners_api_key.

webhook_secret — секрет подписи исходящих вебхуков (HMAC-SHA256,
заголовок X-Signature; шлёт notify, контракт — его модуль
webhooks/partner_client.py и docs/websocket.md). Выдаётся вместе с
ключом и тоже показывается один раз; хранится открытым текстом (его
читает подписывающий).
"""
from __future__ import annotations

import hashlib
import secrets

# Длина случайной части ключа (байт) и секрета вебхука (байт):
# 16 байт = 128 бит энтропии у ключа, 32 байта у секрета.
_KEY_RANDOM_BYTES = 16
_SECRET_RANDOM_BYTES = 32


def generate_api_key(*, test: bool) -> str:
    """Сгенерировать новый ключ: pk_test_… / pk_live_… (32 hex)."""
    prefix = "pk_test" if test else "pk_live"
    return f"{prefix}_{secrets.token_hex(_KEY_RANDOM_BYTES)}"


def generate_webhook_secret() -> str:
    """Сгенерировать секрет подписи вебхуков (64 hex)."""
    return secrets.token_hex(_SECRET_RANDOM_BYTES)


def hash_api_key(raw_key: str) -> str:
    """sha256-hex ключа — то, что лежит в partners.api_key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def is_test_key(raw_key: str) -> bool:
    """Ключ тестовый (pk_test_*)? От вида ключа зависит is_test заказа."""
    return raw_key.startswith("pk_test_")


def parse_api_key(raw_key: str) -> tuple[str, str]:
    """Разобрать ключ на (префикс, hex-часть) — для валидации формата.

    Валидный ключ: pk_test_<hex> или pk_live_<hex>, hex — 32 символа
    [0-9a-f]. Вернуть префикс «pk_test»/«pk_live» и hex; на невалидном
    формате — пустые строки (api-слой отвечает 401 invalid_api_key).
    """
    for prefix in ("pk_test", "pk_live"):
        candidate = f"{prefix}_"
        if raw_key.startswith(candidate):
            hex_part = raw_key[len(candidate):]
            if len(hex_part) == _KEY_RANDOM_BYTES * 2 and _is_hex(hex_part):
                return prefix, hex_part
    return "", ""


def _is_hex(s: str) -> bool:
    return all(c in "0123456789abcdef" for c in s)
