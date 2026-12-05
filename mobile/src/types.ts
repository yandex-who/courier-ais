export type Role = "client" | "courier" | "admin";

export type OrderStatus =
  | "Создан" | "Назначен" | "Забран" | "В пути" | "Доставлен" | "Отменён";

export type Address = {
  text: string;
  lat: number;
  lon: number;
  details?: string; // подъезд, этаж
};

export type Order = {
  id: number;
  status: OrderStatus;
  pickup: Address;
  delivery: Address;
  recipient: { name: string; phone: string };
  parcel: { size: "S" | "M" | "L"; weight: number; fragile?: boolean; description?: string };
  cost: number;          // рубли
  createdAt: string;     // ISO 8601
  expectedAt?: string;   // ожидаемое время доставки
  deliveredAt?: string;
  cancelReason?: string;
};

export const FINAL_STATUSES: OrderStatus[] = ["Доставлен", "Отменён"];