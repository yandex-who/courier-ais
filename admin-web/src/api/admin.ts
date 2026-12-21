import { request, requestBlob } from "./client";
import type {
  AdminOrderListResponse,
  BlockUserResponse,
  CourierModerationResponse,
  DashboardResponse,
  MeResponse,
  NotificationList,
  OrderHistoryResponse,
  OrderResponse,
  OrderRouteResponse,
  OrderStatus,
  OrdersReportResponse,
  PartnerModerationResponse,
  PendingCouriersListResponse,
  PendingPartnersListResponse,
  ProblematicOrdersListResponse,
  ReassignResponse,
  TokenResponse,
  UnblockUserResponse,
} from "./types";

// ---------- Аутентификация ----------

export function loginRequest(email: string, password: string): Promise<TokenResponse> {
  return request<TokenResponse>("POST", "/v1/auth/login", {
    body: { email, password },
    auth: false,
  });
}

export function logoutRequest(refreshToken: string): Promise<unknown> {
  return request<unknown>("POST", "/v1/auth/logout", {
    body: { refresh_token: refreshToken },
    auth: false,
    skipUnauthorized: true,
  });
}

export function fetchMe(signal?: AbortSignal): Promise<MeResponse> {
  return request<MeResponse>("GET", "/v1/auth/me", { signal });
}

// ---------- Заказы ----------

export type AdminOrderSearchParams = {
  q?: string;
  status?: OrderStatus;
  page?: number;
  page_size?: number;
};

export function fetchAdminOrders(
  params: AdminOrderSearchParams,
  signal?: AbortSignal,
): Promise<AdminOrderListResponse> {
  return request<AdminOrderListResponse>("GET", "/v1/admin/orders", {
    query: {
      q: params.q,
      status: params.status,
      page: params.page,
      page_size: params.page_size,
    },
    signal,
  });
}

export function fetchOrder(orderId: number, signal?: AbortSignal): Promise<OrderResponse> {
  return request<OrderResponse>("GET", `/v1/orders/${orderId}`, { signal });
}

export function fetchOrderHistory(
  orderId: number,
  signal?: AbortSignal,
): Promise<OrderHistoryResponse> {
  return request<OrderHistoryResponse>("GET", `/v1/admin/orders/${orderId}/history`, {
    signal,
  });
}

/** Маршрут курьера заказа из dispatch (404 — маршрут ещё не построен). */
export function fetchOrderRoute(
  orderId: number,
  signal?: AbortSignal,
): Promise<OrderRouteResponse> {
  return request<OrderRouteResponse>("GET", `/v1/admin/orders/${orderId}/route`, {
    signal,
  });
}

export function reassignOrder(
  orderId: number,
  newCourierId: number,
  reason: string,
): Promise<ReassignResponse> {
  return request<ReassignResponse>("POST", `/v1/admin/orders/${orderId}/reassign`, {
    body: { new_courier_id: newCourierId, reason },
  });
}

export function cancelOrder(orderId: number, reason: string): Promise<OrderResponse> {
  return request<OrderResponse>("POST", `/v1/orders/${orderId}/cancel`, {
    body: { reason },
  });
}

// ---------- Дашборд и проблемные заказы ----------

export function fetchDashboard(signal?: AbortSignal): Promise<DashboardResponse> {
  return request<DashboardResponse>("GET", "/v1/admin/dashboard", { signal });
}

export function fetchProblematicOrders(
  signal?: AbortSignal,
): Promise<ProblematicOrdersListResponse> {
  return request<ProblematicOrdersListResponse>("GET", "/v1/admin/orders/problematic", {
    signal,
  });
}

// ---------- Модерация курьеров ----------

export function fetchPendingCouriers(
  signal?: AbortSignal,
): Promise<PendingCouriersListResponse> {
  return request<PendingCouriersListResponse>("GET", "/v1/admin/couriers/pending", {
    signal,
  });
}

export function approveCourier(
  userId: number,
  note?: string,
): Promise<CourierModerationResponse> {
  return request<CourierModerationResponse>(
    "POST",
    `/v1/admin/couriers/${userId}/approve`,
    { body: { note: note?.trim() || null } },
  );
}

export function rejectCourier(
  userId: number,
  reason: string,
): Promise<CourierModerationResponse> {
  return request<CourierModerationResponse>(
    "POST",
    `/v1/admin/couriers/${userId}/reject`,
    { body: { reason } },
  );
}

// ---------- Модерация партнёров ----------

export function fetchPendingPartners(
  signal?: AbortSignal,
): Promise<PendingPartnersListResponse> {
  return request<PendingPartnersListResponse>("GET", "/v1/admin/partners/pending", {
    signal,
  });
}

export function approvePartner(
  partnerId: number,
  note?: string,
): Promise<PartnerModerationResponse> {
  return request<PartnerModerationResponse>(
    "POST",
    `/v1/admin/partners/${partnerId}/approve`,
    { body: { note: note?.trim() || null } },
  );
}

export function rejectPartner(
  partnerId: number,
  reason: string,
): Promise<PartnerModerationResponse> {
  return request<PartnerModerationResponse>(
    "POST",
    `/v1/admin/partners/${partnerId}/reject`,
    { body: { reason } },
  );
}

export function blockPartner(
  partnerId: number,
  reason: string,
): Promise<PartnerModerationResponse> {
  return request<PartnerModerationResponse>(
    "POST",
    `/v1/admin/partners/${partnerId}/block`,
    { body: { reason } },
  );
}

export function unblockPartner(
  partnerId: number,
  note?: string,
): Promise<PartnerModerationResponse> {
  return request<PartnerModerationResponse>(
    "POST",
    `/v1/admin/partners/${partnerId}/unblock`,
    { body: { note: note?.trim() || null } },
  );
}

/**
 * Перевыпуск API-ключа партнёра. В текущем core такой админский эндпойнт
 * отсутствует (у партнёра есть собственный POST /v1/partners/key/reissue);
 * вызывающий код обрабатывает 404/405/501 как «недоступно» и показывает
 * fallback-подсказку.
 */
export function reissuePartnerApiKey(
  partnerId: number,
): Promise<PartnerModerationResponse> {
  return request<PartnerModerationResponse>(
    "POST",
    `/v1/admin/partners/${partnerId}/api-key/reissue`,
    { body: {} },
  );
}

// ---------- Пользователи ----------

export function blockUser(userId: number, reason: string): Promise<BlockUserResponse> {
  return request<BlockUserResponse>("POST", `/v1/admin/users/${userId}/block`, {
    body: { reason },
  });
}

export function unblockUser(userId: number, note?: string): Promise<UnblockUserResponse> {
  return request<UnblockUserResponse>("POST", `/v1/admin/users/${userId}/unblock`, {
    body: { note: note?.trim() || null },
  });
}

// ---------- Отчёты ----------

export function fetchOrdersReport(
  dateFrom: string,
  dateTo: string,
  signal?: AbortSignal,
): Promise<OrdersReportResponse> {
  return request<OrdersReportResponse>("GET", "/v1/reports/orders", {
    query: { date_from: dateFrom, date_to: dateTo },
    signal,
  });
}

export function downloadOrdersCsv(
  dateFrom: string,
  dateTo: string,
  signal?: AbortSignal,
): Promise<{ blob: Blob; filename: string | null }> {
  return requestBlob(
    "/v1/reports/orders/csv",
    { date_from: dateFrom, date_to: dateTo },
    signal,
  );
}

// ---------- Уведомления ----------

export function fetchNotifications(
  limit = 100,
  signal?: AbortSignal,
): Promise<NotificationList> {
  return request<NotificationList>("GET", "/v1/notifications", {
    query: { limit },
    signal,
  });
}
