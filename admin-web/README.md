# Веб-панель администратора

Одностраничное веб-приложение (React + TypeScript + Ant Design + Vite + react-router). Исполняется **в браузере**; своего сервера у него нет. Nginx раздаёт собранные файлы и проксирует запросы `/v1/...`, `/ws/...` к сервисам бэкенда — поэтому в коде все адреса относительные (`fetch("/v1/admin/dashboard")`), а CORS не нужен.

## Что умеет панель

| Раздел | Возможности |
|---|---|
| Вход | `POST /v1/auth/login`, токены в памяти + `localStorage`, любой `401` сбрасывает сессию и возвращает на вход, доступ только роли `admin` |
| Дашборд | `GET /v1/admin/dashboard` + `/v1/admin/orders/problematic`, автообновление раз в 30/60 с, простые графики на AntD Progress, проблемные заказы с причинами, ручное переназначение и отмена с причиной |
| Заказы | Поиск `GET /v1/admin/orders` по номеру/телефону/адресу, фильтры статуса и периода (период — по текущей странице, серверный поиск дат пока не принимает), пагинация, фильтры сохраняются в URL и при возврате из карточки |
| Карточка заказа | Данные заказа и участники, `GET /v1/admin/orders/{id}/history` в AntD Timeline (статус, время, инициатор, комментарий), SVG-схема маршрута + живая позиция курьера по WebSocket `/ws/orders/{id}/position`, лента уведомлений по заказу, переназначение/отмена |
| Курьеры | Очередь заявок `GET /v1/admin/couriers/pending`, одобрение/отклонение с причиной, блокировка/разблокировка пользователя через Popconfirm |
| Партнёры | Очередь заявок `GET /v1/admin/partners/pending`, одобрение/отклонение, блокировка/разблокировка, кнопка перевыпуска API-ключа с модалкой «ключ показывается один раз». В core пока **нет** админского эндпойнта `/v1/admin/partners/{id}/api-key/reissue`, поэтому при нажатии показывается понятная fallback-подсказка; у партнёра есть собственная ручка `POST /v1/partners/key/reissue` |
| Заявки | Общая очередь модерации курьеров и партнёров с вкладками |
| Отчёты | `GET /v1/reports/orders` за период + «Скачать CSV» (`GET /v1/reports/orders/csv`, имя файла берётся из `Content-Disposition`); если эндпойнт отсутствует на сервере — мягкая заглушка вместо падения |
| Карта курьеров | Активные заказы с курьером (список обновляется раз в 10 с), выбранный заказ на Яндекс.Картах (JS API, при отсутствии `VITE_YANDEX_MAPS_API_KEY` — SVG-схема), живая позиция курьера по WebSocket, клик по маркеру открывает карточку заказа |

## Запуск

### 1. Разработка (Vite dev-сервер)

```bash
# из корня репозитория
cp .env.example .env            # один раз
docker compose up --build -d    # бэкенд + Nginx на http://localhost:<HTTP_PORT>

cd admin-web
npm install                     # один раз
npm run dev                     # панель на http://localhost:5173
```

Vite проксирует `/v1`, `/ws` и `/health` на Nginx. Адрес HTTP определяется так: `VITE_PROXY_TARGET` из `admin-web/.env` → иначе `HTTP_PORT` из корневого `.env` (например, `http://localhost:8088`) → иначе `http://localhost`. Адрес WebSocket берётся из `VITE_WS_PROXY_TARGET`, а если он не задан — из HTTP-адреса заменой `http` на `ws`. Пример конфигурации со всеми переменными — в [`admin-web/.env.example`](.env.example) (файл `.env` в Git не попадает).

### 2. Сборка и раздача через Nginx

```bash
cd admin-web
npm run build                   # typecheck + сборка в admin-web/dist
cd ..
docker compose up -d            # Nginx раздаёт admin-web/dist на http://localhost:<HTTP_PORT>/
```

`dist/` в репозиторий не попадает (он в `.gitignore`). В production панель и API живут на одном origin за Nginx, поэтому прокси Vite нужен только в разработке.

### Аккаунт администратора

Отдельного seed в бэкенде нет. Для локальной проверки можно создать админа через публичный `POST /v1/auth/register`:

```bash
cd admin-web
npm run seed:admin
# по умолчанию: admin@example.com / Admin12345, API_URL=http://localhost:8088
# переопределяется переменными API_URL, ADMIN_EMAIL, ADMIN_PASSWORD, ADMIN_NAME, ADMIN_PHONE
```

### Проверка типов

```bash
cd admin-web
npm run typecheck
```

## Переменные окружения (`admin-web/.env`)

| Переменная | Назначение |
|---|---|
| `VITE_PROXY_TARGET` | Адрес Nginx для dev-прокси `/v1`, `/ws`, `/health` (по умолчанию берётся из корневого `.env` `HTTP_PORT`) |
| `VITE_WS_PROXY_TARGET` | Отдельный адрес WebSocket-прокси для `/ws` (по умолчанию вычисляется из `VITE_PROXY_TARGET`/fallback-адреса заменой `http` на `ws`) |
| `VITE_YANDEX_MAPS_API_KEY` | Ключ JavaScript API Яндекс.Карт для раздела «Карта курьеров». Пусто — SVG-схема маршрута |

Шаблон окружения со всеми переменными и комментариями — [`admin-web/.env.example`](.env.example).
