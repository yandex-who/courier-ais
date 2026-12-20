// ВРЕМЕННО: типы описаны вручную по docs/openapi/core.json (quote, PATCH, OrderResponse с price_rub)
// и docs/openapi/notify.json. schema.ts в репозитории устарел; после `npm run gen:api` эти типы
// нужно заменить на Schemas[...] и удалить этот файл.
import type { components } from "./schema";

export type OrderStatus = components["schemas"]["OrderStatus"];
export type ParcelSize = "S" | "M" | "L";

export type AddressInput = { text: string; lat?: number | null; lon?: number | null; extra?: string | null };
export type AddressOut = { text: string; lat: number; lon: number; extra?: string | null };
export type Parcel = {
  weight_kg: number;
  size?: ParcelSize;
  length_cm?: number | null;
  width_cm?: number | null;
  height_cm?: number | null;
  fragile?: boolean;
};
export type Recipient = { name: string; phone: string; email?: string | null };

export type CreateOrderRequest = {
  pickup: AddressInput;
  dropoff: AddressInput;
  parcel: Parcel;
  recipient: Recipient;
  comment?: string | null;
};
export type QuoteRequest = { pickup: AddressInput; dropoff: AddressInput; parcel: Parcel };
export type OrderQuote = { price_rub: number; distance_km: number; eta_minutes: number; size: ParcelSize };
/** PATCH /v1/orders/{id}: все поля необязательные, меняются только переданные */
export type UpdateOrderRequest = Partial<CreateOrderRequest>;

export type OrderFull = {
  id: number;
  status: OrderStatus;
  courier_id?: number | null;
  pickup: AddressOut;
  dropoff: AddressOut;
  parcel: Parcel;
  recipient: Recipient;
  comment?: string | null;
  price_rub: number;
  expected_at?: string | null;
  created_at: string;
  updated_at: string;
};

// notify.json
export type NotificationOut = {
  id: number;
  order_id: number;
  type: string; // в схеме просто строка; значения — NotificationType из backend/common/enums.py
  text: string;
  created_at: string;
  is_read: boolean;
};
export type NotificationList = { items: NotificationOut[]; unread_count: number };
