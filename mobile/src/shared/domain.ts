import type { Schemas } from "./api";

export type Role = Schemas["Role"];
export type OrderStatus = Schemas["OrderStatus"];

export const STATUS_LABEL: Record<OrderStatus, string> = {
  created: "Создан",
  assigned: "Назначен",
  picked_up: "Забран",
  in_transit: "В пути",
  delivered: "Доставлен",
  cancelled: "Отменён",
};

export const FINAL_STATUSES: OrderStatus[] = ["delivered", "cancelled"];

export const fmtDate = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("ru-RU") : "");

// Строка списка заказов: клиентский и курьерский списки в контракте отдают одинаковые поля
export type Row = { id: number; status: OrderStatus; address: string; recipient: string };

export const toRow = (o: {
  id: number;
  status: OrderStatus;
  dropoff_text: string;
  recipient_name: string;
}): Row => ({ id: o.id, status: o.status, address: o.dropoff_text, recipient: o.recipient_name });
