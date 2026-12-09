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
