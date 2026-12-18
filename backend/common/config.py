import os

DATABASE_URL = os.environ.get("DATABASE_URL", "")
RABBITMQ_URL = os.environ.get("RABBITMQ_URL", "")
REDIS_URL = os.environ.get("REDIS_URL", "")
CORE_URL = os.environ.get("CORE_URL", "http://core:8000")
DISPATCH_URL = os.environ.get("DISPATCH_URL", "http://dispatch:8000")
TRACKING_URL = os.environ.get("TRACKING_URL", "http://tracking:8000")
YANDEX_GEOCODER_KEY = os.environ.get("YANDEX_GEOCODER_KEY", "")

# Зона обслуживания: bbox в формате "lon1,lat1~lon2,lat2".
# По умолчанию — прямоугольник вокруг Санкт-Петербурга и Ленинградской области.
# Точный полигон можно будет добавить позже, не меняя контракт API.
SERVICE_AREA_BBOX = os.environ.get("SERVICE_AREA_BBOX", "27.5,58.4~36.0,61.8")

# Подпись токенов доступа: общий секрет, токен проверяется в каждом сервисе (АК-5)
JWT_SECRET = os.environ.get("JWT_SECRET", "")
JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256")
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")


def require_jwt_secret() -> str:
    """Вернуть JWT_SECRET или упасть на старте, если он не задан.

    Небезопасные дефолты вроде "jwt_secret" запрещены: с ними токены можно
    подделать, а разные дефолты в core/notify ломают проверку токенов.
    """
    if not JWT_SECRET:
        raise RuntimeError(
            "JWT_SECRET не задан. Укажите длинную случайную строку в окружении "
            "(см. .env.example); без неё проверка токенов невозможна."
        )
    return JWT_SECRET


SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT") or 1025)
SMTP_FROM = os.environ.get("SMTP_FROM", "no-reply@courier-ais.local")
PUSH_PROVIDER = os.environ.get("PUSH_PROVIDER", "mock")

# Фоновая доставка уведомлений (sender).
# NOTIFY_SENDER_ENABLED=false отключает sender в этом процессе (например,
# в API-воркерах при вынесении sender в отдельный worker).
NOTIFY_SENDER_ENABLED = os.environ.get("NOTIFY_SENDER_ENABLED", "true").lower() not in (
    "0",
    "false",
    "no",
)
NOTIFY_SENDER_LEASE_SECONDS = int(os.environ.get("NOTIFY_SENDER_LEASE_SECONDS") or 300)
# Retention: 0 отключает очистку соответствующей таблицы.
NOTIFY_RETENTION_DAYS = int(
    os.environ["NOTIFY_RETENTION_DAYS"]
    if "NOTIFY_RETENTION_DAYS" in os.environ
    else 90
)
NOTIFY_PROCESSED_RETENTION_DAYS = int(
    os.environ["NOTIFY_PROCESSED_RETENTION_DAYS"]
    if "NOTIFY_PROCESSED_RETENTION_DAYS" in os.environ
    else 30
)

# MVP: адрес получателя синтезируется из user_id (см. notify/.../contacts.py).
# В dev письма уходят в MailHog, которому адрес не важен.
NOTIFY_EMAIL_DOMAIN = os.environ.get("NOTIFY_EMAIL_DOMAIN", "courier-ais.local")
