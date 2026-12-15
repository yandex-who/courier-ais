"""
Хеширование паролей для модуля identity.

PBKDF2-HMAC-SHA256 из стандартной библиотеки (bcrypt не входит в зависимости
сервиса). Формат хранения: `pbkdf2$iterations$salt$hash` (hex).
"""
import hashlib
import hmac
import secrets

# OWASP-рекомендация для PBKDF2-HMAC-SHA256.
_PBKDF2_ITERATIONS = 600_000
_SALT_BYTES = 16
_KEY_LENGTH = 32


def hash_password(password: str) -> str:
    """Хешировать пароль: pbkdf2_hmac(sha256), формат `pbkdf2$iterations$salt$hash`."""
    salt = secrets.token_hex(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), _PBKDF2_ITERATIONS, dklen=_KEY_LENGTH
    ).hex()
    return f"pbkdf2${_PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    """Проверить пароль против хеша из БД (constant-time сравнение)."""
    try:
        scheme, iterations, salt, digest = stored.split("$", 3)
    except ValueError:
        return False
    if scheme != "pbkdf2":
        return False
    try:
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), salt.encode(), int(iterations), dklen=len(digest) // 2
        ).hex()
    except ValueError:
        return False
    return hmac.compare_digest(candidate, digest)
