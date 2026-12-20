// Типы берём из docs/openapi/core.json: `npm run gen:api` пересоздаёт src/api/schema.ts.
// Руками schema.ts не правим. Расхождение с контрактом — баг-репорт владельцу модуля, не костыль здесь.
import { request } from "./client";
import type { components } from "./schema";
import type {
  CreateOrderRequest,
  NotificationList,
  OrderFull,
  OrderQuote,
  QuoteRequest,
  UpdateOrderRequest,
} from "./types";

export type Schemas = components["schemas"];

export const api = {
  // --- identity (Макар, /v1/auth/*) ---
  login: (body: Schemas["LoginRequest"]) =>
    request<Schemas["TokenResponse"]>("POST", "/v1/auth/login", { body, auth: false }),
  register: (body: Schemas["RegisterRequest"]) =>
    request<Schemas["MeResponse"]>("POST", "/v1/auth/register", { body, auth: false }),
  me: () => request<Schemas["MeResponse"]>("GET", "/v1/auth/me"),
  logout: () => request<unknown>("POST", "/v1/auth/logout"),

  // --- заказы клиента ---
  orders: (page = 1, pageSize = 100) =>
    request<Schemas["OrderListResponse"]>("GET", "/v1/orders", { query: { page, page_size: pageSize } }),
  order: (id: number) => request<OrderFull>("GET", `/v1/orders/${id}`),
  // POST /v1/orders/quote: предпросмотр стоимости и времени (422 — адрес не найден, 503 — геокодер недоступен)
  quote: (body: QuoteRequest) => request<OrderQuote>("POST", "/v1/orders/quote", { body }),
  createOrder: (body: CreateOrderRequest) => request<OrderFull>("POST", "/v1/orders", { body }),
  // PATCH: пока заказ «Создан»/«Назначен»; после «Забран» сервер отвечает 409
  updateOrder: (id: number, body: UpdateOrderRequest) => request<OrderFull>("PATCH", `/v1/orders/${id}`, { body }),
  cancelOrder: (id: number, reason: string) =>
    request<OrderFull>("POST", `/v1/orders/${id}/cancel`, { body: { reason } }),

  // --- уведомления (notify, через Nginx: /v1/notifications) ---
  notifications: (opts: { unread?: boolean; limit?: number; beforeId?: number } = {}) =>
    request<NotificationList>("GET", "/v1/notifications", {
      query: { unread: opts.unread ? "true" : undefined, limit: opts.limit, before_id: opts.beforeId },
    }),
  markNotificationRead: (id: number) => request<void>("POST", `/v1/notifications/${id}/read`),
  markAllNotificationsRead: () => request<{ marked: number }>("POST", "/v1/notifications/read-all"),

  // --- курьер ---
  courierOrders: () => request<Schemas["CourierOrdersListResponse"]>("GET", "/v1/couriers/orders"),
  startShift: () => request<Schemas["StartShiftResponse"]>("POST", "/v1/couriers/shift/start"),
  endShift: () => request<Schemas["EndShiftResponse"]>("POST", "/v1/couriers/shift/end"),
  updateOrderStatus: (id: number, target_status: Schemas["OrderStatus"]) =>
    request<Schemas["CourierOrderResponse"]>("POST", `/v1/couriers/orders/${id}/status`, { body: { target_status } }),
  refuseOrder: (id: number, reason: string) =>
    request<Schemas["CourierOrderResponse"]>("POST", `/v1/couriers/orders/${id}/refuse`, { body: { reason } }),
};
