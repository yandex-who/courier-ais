# Сервис «Трекинг»

Схема БД: `tracking` (учётная запись `tracking_user` видит только её).

Модули:
- `app/modules/ingest/` — M9 Приём геопозиции
- `app/modules/broadcast/` — M10 Трансляция положения
- `app/modules/storage/` — M11 Хранение треков

Внутри каждого модуля три слоя: `api.py` → `service.py` → `repository.py`.
Вызывать вниз можно, вверх и «через слой» — нельзя.

Публичный и внутренний API разделены по файлам внутри доменного модуля `ingest`:

- `app/modules/ingest/api.py` — внутренний межсервисный API `/internal/positions`;
- `app/modules/ingest/public_api.py` — публичные ручки приложения курьера:
  - `POST /v1/tracking/points` — одна точка;
  - `POST /v1/tracking/points/batch` — пакет до 1000 точек.

Публичные ручки требуют JWT с ролью `courier` (401 без токена, 403 для других ролей).
`courier_id` берётся из токена (`sub`); если передать его в теле — 422. Валидация координат,
времени и идемпотентность остаются в `service.py`.
