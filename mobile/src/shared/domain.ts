import type { Schemas } from "./api";

// В core.json role/status у пользователя — string (без enum-компонента Role), поэтому держим union для UI-логики.
export type Role = "client" | "courier" | "admin";
export type OrderStatus = Schemas["OrderStatus"];

export const STATUS_LABEL: Record<OrderStatus, string> = {
  created: "Создан",
  assigned: "Назначен",
  picked_up: "Забран",
  in_transit: "В пути",
  delivered: "Доставлен",
  cancelled: "Отменён",
};

export type ShiftStatus = Schemas["ShiftStatus"];

export const SHIFT_LABEL: Record<ShiftStatus, string> = {
  free: "Свободен",
  busy: "Занят",
  off: "Не на смене",
};

/** Следующий статус, который курьер отмечает одной кнопкой (БТ-15) */
export const NEXT_STATUS: Partial<Record<OrderStatus, OrderStatus>> = {
  assigned: "picked_up",
  picked_up: "in_transit",
  in_transit: "delivered",
};

/**
 * Курьер, заявку которого ещё не подтвердили. status в контракте — свободная строка без enum,
 * поэтому «не подтверждён» = любое значение, кроме "active".
 */
export const isCourierPending = (user: { role: string; status: string } | null | undefined) =>
  !!user && user.role === "courier" && user.status !== "active";

export const FINAL_STATUSES: OrderStatus[] = ["delivered", "cancelled"];

export const fmtDate = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("ru-RU") : "");

// Строка списка заказов: клиентский и курьерский списки в контракте отдают одинаковые поля
// pickup есть только у курьерского списка: в клиентском (OrderShortResponse) адреса забора нет
export type Row = { id: number; status: OrderStatus; address: string; recipient: string; pickup?: string };

export const toRow = (o: {
  id: number;
  status: OrderStatus;
  dropoff_text: string;
  recipient_name: string;
  pickup_text?: string;
}): Row => ({
  id: o.id,
  status: o.status,
  address: o.dropoff_text,
  recipient: o.recipient_name,
  pickup: o.pickup_text,
});
