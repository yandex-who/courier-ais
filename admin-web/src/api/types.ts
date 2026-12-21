// Типы ответов и запросов бэкенда (сверены с docs/openapi/core.json, notify.json).

export type OrderStatus =
  | "created"
  | "assigned"
  | "picked_up"
  | "in_transit"
  | "delivered"
  | "cancelled";

export type Initiator = "client" | "courier" | "admin" | "partner" | "system";

export type UserRole = "client" | "courier" | "admin";

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  refresh_expires_in: number;
}

export interface MeResponse {
  id: number;
  name: string;
  email: string;
  phone: string;
  role: UserRole | string;
  status: string;
  created_at: string;
}

// ---------- Заказы ----------

export interface Address {
  text: string;
  lat: number;
  lon: number;
  extra?: string | null;
}

export interface Parcel {
  weight_kg: number;
  size: "S" | "M" | "L";
  length_cm?: number | null;
  width_cm?: number | null;
  height_cm?: number | null;
  fragile?: boolean;
}

export interface Recipient {
  name: string;
  phone: string;
  email?: string | null;
}

export interface OrderResponse {
  id: number;
  status: OrderStatus;
  client_id: number | null;
  partner_id: number | null;
  external_id: string | null;
  courier_id: number | null;
  pickup: Address;
  dropoff: Address;
  parcel: Parcel;
  recipient: Recipient;
  comment: string | null;
  is_test: boolean;
  auto_assign_disabled: boolean;
  price_rub: number;
  expected_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminOrderListItem {
  id: number;
  status: OrderStatus;
  courier_id: number | null;
  recipient_name: string;
  recipient_phone: string;
  dropoff_text: string;
  is_test: boolean;
  price_rub: number;
  created_at: string;
}

export interface AdminOrderListResponse {
  items: AdminOrderListItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface OrderHistoryItem {
  id: number;
  from_status: OrderStatus | null;
  to_status: OrderStatus;
  initiator: Initiator;
  initiator_id: number | null;
  reason: string | null;
  created_at: string;
}

export interface OrderHistoryResponse {
  order_id: number;
  items: OrderHistoryItem[];
  total: number;
}

// ---------- Маршрут заказа (геометрия из dispatch) ----------

export interface RouteStop {
  order_id: number;
  stop_type: "pickup" | "dropoff" | string;
  address_text: string;
  lat: number;
  lon: number;
  seq: number;
  degraded: boolean;
}

export interface LineStringGeometry {
  type: "LineString";
  /** GeoJSON: [lon, lat] */
  coordinates: Array<[number, number]>;
}

export interface OrderRouteResponse {
  order_id: number;
  courier_id: number;
  distance_km: number;
  duration_min: number;
  degraded: boolean;
  stops: RouteStop[];
  geometry: LineStringGeometry | null;
  built_at: string;
}

export interface ProblematicOrder {
  id: number;
  status: OrderStatus;
  courier_id: number | null;
  recipient_name: string;
  dropoff_text: string;
  created_at: string;
  expected_at: string | null;
  age_minutes: number;
  reasons: string[];
}

export interface ProblematicOrdersListResponse {
  items: ProblematicOrder[];
  total: number;
  generated_at: string;
}

export interface ReassignResponse {
  order_id: number;
  status: OrderStatus;
  courier_id: number;
  previous_courier_id: number | null;
  auto_assign_disabled: boolean;
}

// ---------- Дашборд ----------

export interface DashboardResponse {
  orders_active: number;
  orders_in_transit: number;
  orders_delivered: number;
  couriers_free: number;
  couriers_busy: number;
  couriers_ending: number;
  couriers_off: number;
  pending_moderation: number;
  problematic_orders: number;
  avg_delivery_minutes: number | null;
  updated_at: string;
}

// ---------- Модерация ----------

export interface PendingCourier {
  user_id: number;
  name: string;
  phone: string;
  email: string;
  status: string;
  created_at: string;
}

export interface PendingCouriersListResponse {
  items: PendingCourier[];
  total: number;
}

export interface CourierModerationResponse {
  user_id: number;
  action: string;
  user_status: string;
  courier_id: number | null;
}

export interface PendingPartner {
  partner_id: number;
  name: string;
  status: string;
  created_at: string;
}

export interface PendingPartnersListResponse {
  items: PendingPartner[];
  total: number;
}

export interface PartnerModerationResponse {
  partner_id: number;
  action: string;
  partner_status: string;
  // Появится, когда модуль partners начнёт выдавать/переключать ключи.
  api_key?: string | null;
  api_key_plain?: string | null;
  key?: string | null;
}

export interface BlockUserResponse {
  user_id: number;
  status: string;
  released_orders: number[];
}

export interface UnblockUserResponse {
  user_id: number;
  status: string;
}

// ---------- Отчёты ----------

export interface OrdersReportResponse {
  date_from: string;
  date_to: string;
  total_orders: number;
  by_status: Record<string, number>;
  in_progress: number;
  delivered: number;
  cancelled: number;
  avg_delivery_minutes: number | null;
  generated_at: string;
}

// ---------- Уведомления ----------

export interface NotificationItem {
  id: number;
  order_id: number;
  type: string;
  text: string;
  created_at: string;
  is_read: boolean;
}

export interface NotificationList {
  items: NotificationItem[];
  unread_count: number;
}
