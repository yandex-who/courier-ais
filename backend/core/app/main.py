"""
Точка входа сервиса core (Ядро).

Подключает все роутеры модулей:
    identity, couriers, orders, partners, admin, reports
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.modules.identity.api import router as identity_router
from app.modules.couriers.api import router as couriers_router
from app.modules.orders.api import router as orders_router
from app.modules.partners.api import router as partners_router
from app.modules.admin.api import router as admin_router
from app.modules.reports.api import router as reports_router

app = FastAPI(
    title="Курьерская АИС: Ядро",
    version="0.1.0",
    description=(
        "Сервис Ядро: пользователи, курьеры и смены, заказы, партнёры, "
        "администрирование, отчётность. Эндпойнты с бизнес-логикой — заглушки "
        "для OpenAPI v0; реальная логика будет добавлена на следующей неделе."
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
