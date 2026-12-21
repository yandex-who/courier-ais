# WebSocket API: Положение курьера по заказу

## Обзор

WebSocket-эндпоинт предоставляет клиенту (заказчику или курьеру) реальное положение курьера, выполняющего заказ. Соединение устанавливается после проверки прав доступа и держится открытым до завершения заказа или разрыва связи.

**Base URL:** `wss://<хост>/ws/orders/{order_id}/position`

Для локального стенда: `ws://localhost:8088/ws/orders/{order_id}/position` (порт задаётся `HTTP_PORT` в корневом `.env`).

---

## Подключение

### URL

```
wss://api.example.com/ws/orders/15/position?token=<JWT_ACCESS_TOKEN>
```

Или через заголовок:

```
wss://api.example.com/ws/orders/15/position
Authorization: Bearer <JWT_ACCESS_TOKEN>
```

### Параметры

| Параметр | Тип | Описание |
|----------|-----|----------|
| `order_id` | `int` (path) | ID заказа в системе core |
| `token` | `string` (query, optional) | Access-токен JWT. Если не передан — берётся из заголовка `Authorization: Bearer` |

### Аутентификация

1. Токен валидируется через `decode_access_token` (подпись, срок жизни, отзыв).
2. Проверяется участие пользователя в заказе через внутренний API core: `GET /internal/orders/{order_id}/participant?user_id=...&role=...`.
3. Роли: `client` (свой заказ), `courier` (назначенный курьер), `admin` (любой).

---

## Формат сообщений

Все сообщения — JSON-строки.

### От сервера к клиенту

#### 1. Положение курьера (`type: "position"`)

```json
{
  "type": "position",
  "lat": 59.9342,
  "lon": 30.3121,
  "recorded_at": "2026-12-18T12:34:56.789Z"
}
```

| Поле | Тип | Описание |
|------|-----|----------|
| `type` | `string` | Всегда `"position"` |
| `lat` | `number` | Широта (WGS84), `-90..90` |
| `lon` | `number` | Долгота (WGS84), `-180..180` |
| `recorded_at` | `string` (ISO 8601) | Время фиксации позиции на сервере |

#### 2. Курьер ещё не прислал позицию (`type: "waiting"`)

Отправляется сразу после успешного подключения, если в Redis нет актуальной позиции курьера.

```json
{
  "type": "waiting"
}
```

#### 3. Heartbeat / Ping (`type: "ping"`)

Отправляется сервером каждые **30 секунд** (настраивается `HEARTBEAT_SECONDS`), если от клиента не было никаких сообщений. Служит для поддержания соединения за балансировщиками (Nginx, мобильные сети).

```json
{
  "type": "ping"
}
```

> **Клиент может игнорировать это сообщение** или отвечать пустым фреймом — сервер просто проверяет, что сокет жив.

---

### От клиента к серверу

Клиент **не обязан** отправлять сообщения. Любой входящий текстовый фрейм сбрасывает таймер heartbeat. Рекомендуется не слать ничего — сервер сам шлёт `ping`.

---

## Коды закрытия (Close Codes)

| Код | Причина (`reason`) | Когда происходит |
|-----|-------------------|------------------|
| `1008` | `unauthorized` | Нет токена, токен невалиден, подпись неверна, срок истёк, отозван |
| `1008` | `forbidden` | Пользователь не участник заказа (чужой заказ или заказ не существует) |
| `4001` | `no courier yet` | Заказ в статусе `created` — курьер ещё не назначен |
| `1000` | `order finished` | Заказ в финальном статусе (`delivered` или `cancelled`) — нормальное завершение |
| `1011` | `service unavailable` | Внутренний сервис core недоступен (не удалось проверить участника) |

> **Важно:** сервер сначала вызывает `websocket.accept()`, затем проверяет права. Это позволяет клиенту получить осмысленный код закрытия и `reason`, а не просто отказ в handshake (HTTP 403).

---

## Жизненный цикл соединения

1. **Handshake** → сервер принимает соединение.
2. **Auth** → валидация JWT + проверка участника через core.
3. **Проверки**:
   - Если заказ `delivered`/`cancelled` → закрываем `1000`.
   - Если курьера нет (`courier_id` null) → закрываем `4001`.
4. **Регистрация** в `Hub` (по `courier_id` и `order_id`).
5. **Первое сообщение**: последняя известная позиция из Redis (`tracking:pos:{courier_id}`) или `{"type":"waiting"}`.
6. **Цикл**:
   - Ждём входящее сообщение от клиента до `HEARTBEAT_SECONDS` (30 с).
   - Если таймаут → шлём `{"type":"ping"}`.
   - Если клиент прислал что-то → таймер сбрасывается.
7. **Разрыв** (клиент отключился, ошибка отправки, сервер закрыл) → удаление из `Hub`.

---

## Heartbeat / Keep-Alive

- **Интервал:** 30 секунд (константа `HEARTBEAT_SECONDS`).
- **Механика:** сервер делает `asyncio.wait_for(websocket.receive_text(), timeout=30)`. При `TimeoutError` шлёт `ping`.
- **Зачем:** Nginx (proxy_read_timeout), мобильные операторы, балансировщики режут безмолвные TCP-соединения. `ping` держит канал открытым.
- **Клиент:** может не отвечать на `ping` — сервер не ждёт pong, просто сбрасывает таймер при любом входящем кадре.

---

## Пример клиента (JavaScript / TypeScript)

```typescript
// ws-client.ts
type PositionMsg = { type: "position"; lat: number; lon: number; recorded_at: string };
type WaitingMsg = { type: "waiting" };
type PingMsg = { type: "ping" };
type ServerMsg = PositionMsg | WaitingMsg | PingMsg;

interface ConnectOptions {
  orderId: number;
  token: string;           // access-token
  host?: string;           // по умолчанию window.location.host
  onMessage?: (msg: PositionMsg) => void;
  onWaiting?: () => void;
  onClose?: (code: number, reason: string) => void;
  onError?: (err: Event) => void;
}

export function connectToOrderPosition({
  orderId,
  token,
  host = window.location.host,
  onMessage,
  onWaiting,
  onClose,
  onError,
}: ConnectOptions): WebSocket {
  const wsUrl = `wss://${host}/ws/orders/${orderId}/position?token=${encodeURIComponent(token)}`;
  const ws = new WebSocket(wsUrl);

  ws.onopen = () => console.log("[WS] connected");

  ws.onmessage = (event) => {
    try {
      const msg: ServerMsg = JSON.parse(event.data);
      switch (msg.type) {
        case "position":
          onMessage?.(msg);
          break;
        case "waiting":
          onWaiting?.();
          break;
        case "ping":
          // heartbeat — можно игнорировать или логировать
          break;
      }
    } catch (e) {
      console.warn("[WS] bad message", event.data);
    }
  };

  ws.onclose = (event) => {
    console.log("[WS] closed", event.code, event.reason);
    onClose?.(event.code, event.reason);
  };

  ws.onerror = (err) => {
    console.error("[WS] error", err);
    onError?.(err);
  };

  return ws;
}

// Использование:
const ws = connectToOrderPosition({
  orderId: 15,
  token: localStorage.getItem("access_token")!,
  onMessage: (msg) => {
    console.log("Курьер:", msg.lat, msg.lon, "в", msg.recorded_at);
    // обновить маркер на карте
  },
  onWaiting: () => console.log("Курьер ещё не прислал позицию"),
  onClose: (code, reason) => {
    if (code === 4001) showToast("Курьер ещё не назначен");
    if (code === 1000) showToast("Заказ завершён");
    if (code === 1008) redirectToLogin();
  },
});

// При размонтировании компонента:
ws.close();
```

---

## Пример клиента (Python)

```python
# ws_client.py
import asyncio
import json
import websockets
from typing import AsyncGenerator

class OrderPositionClient:
    def __init__(self, host: str, order_id: int, token: str):
        self.url = f"wss://{host}/ws/orders/{order_id}/position?token={token}"

    async def listen(self) -> AsyncGenerator[dict, None]:
        async with websockets.connect(self.url) as ws:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                yield msg

async def main():
    client = OrderPositionClient("api.example.com", 15, "eyJhbGciOiJIUzI1NiIs...")
    async for msg in client.listen():
        if msg.get("type") == "position":
            print(f"lat={msg['lat']} lon={msg['lon']} at={msg['recorded_at']}")
        elif msg.get("type") == "waiting":
            print("waiting for courier...")
        elif msg.get("type") == "ping":
            pass  # heartbeat

if __name__ == "__main__":
    asyncio.run(main())
```

---

## Ошибки и повторное подключение

| Ситуация | Рекомендация |
|----------|--------------|
| `1008 unauthorized` | Обновить access-токен через `/v1/auth/refresh`, затем переподключиться |
| `4001 no courier yet` | Подождать 5–10 сек, повторить (курьер назначается асинхронно) |
| `1000 order finished` | Не переподключаться — заказ завершён |
| `1011 service unavailable` | Экспоненциальный бэк-офф (1с, 2с, 5с, 10с…) |
| Сетевой разрыв (нет close frame) | Переподключиться сразу с тем же токеном |

---

## Архитектурные заметки

- **Hub** хранит подписчиков в памяти процесса tracking. При масштабировании (несколько инстансов tracking) используется Redis Pub/Sub для рассылки позиций между инстансами (реализовано в `listener.py` → `run_redis_listener`).
- Позиции курьеров пишутся в Redis ключом `tracking:pos:{courier_id}` с TTL 120 секунд публичными ручками приёма геопозиции `POST /v1/tracking/points` (одна точка) и `POST /v1/tracking/points/batch` (пакет до 1000 точек).
- Проверка участника идёт через `core` (`GET /internal/orders/{id}/participant`) — значит, core должен быть доступен при коннекте.
- WebSocket транслирует **real-time поток**: сообщения в сокет не сохраняются. Сами точки сохраняются в БД `tracking.track_points` (retention `TRACK_RETENTION_DAYS`, по умолчанию 90 дней), но публичного REST-эндпойнта для чтения истории треков пока нет — он в планах развития.

---

## Сводная таблица

| Аспект | Значение |
|--------|----------|
| Протокол | WebSocket (RFC 6455) over TLS (wss://) |
| Эндпоинт | `/ws/orders/{order_id}/position` |
| Аутентификация | JWT access-token (query `token` или header `Authorization: Bearer`) |
| Авторизация | Участник заказа (client/courier/admin) через core |
| Heartbeat | Серверный `ping` каждые 30 с при безмолвном клиенте |
| Формат позиции | `{type:"position", lat:number, lon:number, recorded_at:string}` |
| Коды закрытия | 1008 (auth/forbidden), 4001 (no courier), 1000 (finished), 1011 (unavailable) |
| Макс. клиентов | Не ограничено (в памяти Hub + Redis Pub/Sub) |