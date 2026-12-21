// Типы берём из docs/openapi/core.json и docs/openapi/notify.json:
// `npm run gen:api` / `npm run gen:notify` пересоздают schema.ts / notify-schema.ts.
// Руками сгенерированные файлы не правим. Расхождение с контрактом — баг-репорт владельцу модуля, не костыль здесь.
import { getRefreshToken, request } from "./client";
import type { components } from "./schema";
import type { components as notifyComponents } from "./notify-schema";
import type { components as trackingComponents } from "./tracking-schema";

export type Schemas = components["schemas"];
export type NotifySchemas = notifyComponents["schemas"];
export type TrackingSchemas = trackingComponents["schemas"];

export const api = {
  // --- identity (Макар, /v1/auth/*) ---
  login: (body: Schemas["LoginRequest"]) =>
    request<Schemas["TokenResponse"]>("POST", "/v1/auth/login", { body, auth: false }),
  register: (body: Schemas["RegisterRequest"]) =>
    request<Schemas["MeResponse"]>("POST", "/v1/auth/register", { body, auth: false }),
  me: () => request<Schemas["MeResponse"]>("GET", "/v1/auth/me"),
  // Контракт: LogoutRequest.refresh_token обязателен, поэтому без refresh-токена выходить нечего
  logout: () => {
    const refresh_token = getRefreshToken();
    return refresh_token
      ? request<Schemas["LogoutResponse"]>("POST", "/v1/auth/logout", { body: { refresh_token } })
      : Promise.resolve(null);
  },

  // --- заказы клиента ---
  orders: (page = 1, pageSize = 100) =>
    request<Schemas["OrderListResponse"]>("GET", "/v1/orders", { query: { page, page_size: pageSize } }),
  order: (id: number) => request<Schemas["OrderResponse"]>("GET", `/v1/orders/${id}`),
  // GET /v1/orders/{id}/route: маршрут курьера по заказу (участники: клиент, курьер, админ)
  orderRoute: (id: number) => request<Schemas["OrderRouteResponse"]>("GET", `/v1/orders/${id}/route`),
  // POST /v1/orders/quote: предпросмотр стоимости и времени (422 — адрес не найден, 503 — геокодер недоступен)
  quote: (body: Schemas["QuoteRequest"]) => request<Schemas["OrderQuoteResponse"]>("POST", "/v1/orders/quote", { body }),
  createOrder: (body: Schemas["CreateOrderRequest"]) =>
    request<Schemas["OrderResponse"]>("POST", "/v1/orders", { body }),
  // PATCH: пока заказ «Создан»/«Назначен»; после «Забран» сервер отвечает 409
  updateOrder: (id: number, body: Schemas["UpdateOrderRequest"]) =>
    request<Schemas["OrderResponse"]>("PATCH", `/v1/orders/${id}`, { body }),
  cancelOrder: (id: number, reason: string) =>
    request<Schemas["OrderResponse"]>("POST", `/v1/orders/${id}/cancel`, { body: { reason } }),

  // --- уведомления (notify, через Nginx: /v1/notifications) ---
  notifications: (opts: { unread?: boolean; limit?: number; beforeId?: number } = {}) =>
    request<NotifySchemas["NotificationList"]>("GET", "/v1/notifications", {
      query: { unread: opts.unread ? "true" : undefined, limit: opts.limit, before_id: opts.beforeId },
    }),
  markNotificationRead: (id: number) => request<void>("POST", `/v1/notifications/${id}/read`),

  // --- курьер ---
  courierOrders: () => request<Schemas["CourierOrdersListResponse"]>("GET", "/v1/couriers/orders"),
  // GET /v1/couriers/orders/{id}: 404 — заказ не существует или не назначен этому курьеру
  courierOrder: (id: number) => request<Schemas["CourierOrderResponse"]>("GET", `/v1/couriers/orders/${id}`),
  // GET /v1/couriers/shift: текущее состояние смены (после перезапуска/перезахода не угадываем его)
  getShift: () => request<Schemas["ShiftStatusResponse"]>("GET", "/v1/couriers/shift"),
  startShift: () => request<Schemas["StartShiftResponse"]>("POST", "/v1/couriers/shift/start"),
  endShift: () => request<Schemas["EndShiftResponse"]>("POST", "/v1/couriers/shift/end"),
  updateOrderStatus: (id: number, target_status: Schemas["OrderStatus"]) =>
    request<Schemas["CourierOrderResponse"]>("POST", `/v1/couriers/orders/${id}/status`, { body: { target_status } }),
  refuseOrder: (id: number, reason: string) =>
    request<Schemas["CourierOrderResponse"]>("POST", `/v1/couriers/orders/${id}/refuse`, { body: { reason } }),

  // --- tracking (геопозиция курьера, через Nginx: /v1/tracking) ---
  // Пакет до 1000 точек; дубли по (courier_id, recorded_at) отбрасывает сервер
  trackingBatch: (points: TrackingSchemas["TrackPointPublicIn"][]) =>
    request<TrackingSchemas["TrackPointBatchResult"]>("POST", "/v1/tracking/points/batch", { body: { points } }),
};
