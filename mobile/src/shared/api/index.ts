// Типы берём из docs/openapi/core.json: `npm run gen:api` пересоздаёт src/api/schema.ts.
// Руками schema.ts не правим. Расхождение с контрактом — баг-репорт владельцу модуля, не костыль здесь.
import { getRefreshToken, request } from "./client";
import type { components } from "./schema";

export type Schemas = components["schemas"];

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

  // --- курьер ---
  courierOrders: () => request<Schemas["CourierOrdersListResponse"]>("GET", "/v1/couriers/orders"),
  // GET /v1/couriers/orders/{id}: 404 — заказ не существует или не назначен этому курьеру
  courierOrder: (id: number) => request<Schemas["CourierOrderResponse"]>("GET", `/v1/couriers/orders/${id}`),
  startShift: () => request<Schemas["StartShiftResponse"]>("POST", "/v1/couriers/shift/start"),
  endShift: () => request<Schemas["EndShiftResponse"]>("POST", "/v1/couriers/shift/end"),
  updateOrderStatus: (id: number, target_status: Schemas["OrderStatus"]) =>
    request<Schemas["CourierOrderResponse"]>("POST", `/v1/couriers/orders/${id}/status`, { body: { target_status } }),
  refuseOrder: (id: number, reason: string) =>
    request<Schemas["CourierOrderResponse"]>("POST", `/v1/couriers/orders/${id}/refuse`, { body: { reason } }),
};
