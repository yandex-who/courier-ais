"""
Точка входа сервиса core (Ядро).

Подключает все роутеры модулей:
    identity, couriers, orders, partners, admin, reports

При старте fail-fast проверяет конфигурацию (app.config.validate_config):
без обязательной env-переменной JWT_SECRET сервис не поднимается —
известный всему миру дефолтный секрет позволял бы подделывать токены.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import validate_config
from app.modules.identity.api import router as identity_router
from app.modules.couriers.api import router as couriers_router
from app.modules.orders.api import router as orders_router
from app.modules.partners.api import router as partners_router
from app.modules.admin.api import router as admin_router
from app.modules.reports.api import router as reports_router

# Fail-fast: ConfigError без JWT_SECRET / с некорректными TTL — сервис
# не стартует. Это осознанно (ревью: небезопасный дефолт jwt_secret).
validate_config()

app = FastAPI(
    title="Курьерская АИС: Ядро",
    version="0.3.0",
    description=(
        "Сервис Ядро: пользователи, курьеры и смены, заказы, партнёры, "
        "администрирование, отчётность.\n\n"
        "Реальная логика (v0.3): аутентификация (register/login/refresh/logout/me), "
        "карточка заказа GET /v1/orders/{order_id} (участники: клиент-создатель, "
        "назначенный курьер, админ), GET /v1/couriers/orders (активные заказы "
        "курьера), GET /v1/couriers/orders/{order_id} (карточка назначенного "
        "заказа). Остальные эндпойнты — заглушки OpenAPI (помечены «(заглушка)»)."
    ),
)

# CORS: разрешаем фронту (admin-web, mobile) дёргать API.
# В проде Nginx проксирует /v1/* на core; в dev — фронт ходит напрямую.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # в проде сузить до конкретных доменов
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(identity_router)
app.include_router(couriers_router)
app.include_router(orders_router)
app.include_router(partners_router)
app.include_router(admin_router)
app.include_router(reports_router)


@app.get("/health", tags=["service"])
def health() -> dict:
    return {"service": "core", "status": "ok"}
