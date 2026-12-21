import type { Initiator, OrderStatus } from "../api/types";

export const ORDER_STATUSES: OrderStatus[] = [
  "created",
  "assigned",
  "picked_up",
  "in_transit",
  "delivered",
  "cancelled",
];

export const STATUS_LABELS: Record<OrderStatus, string> = {
  created: "Создан",
  assigned: "Назначен",
  picked_up: "Забран",
  in_transit: "В пути",
  delivered: "Доставлен",
  cancelled: "Отменён",
};

const ACTIVE_ORDER_STATUSES: readonly OrderStatus[] = [
  "created",
  "assigned",
  "picked_up",
  "in_transit",
];

export function orderStatusActive(status: string): boolean {
  return (ACTIVE_ORDER_STATUSES as readonly string[]).includes(status);
}

export const INITIATOR_LABELS: Record<Initiator, string> = {
  client: "Клиент",
  courier: "Курьер",
  admin: "Администратор",
  partner: "Партнёр",
  system: "Система",
};

export const PROBLEM_REASON_LABELS: Record<string, string> = {
  no_courier: "Нет курьера",
  expected_at_overdue: "Просрочено",
  no_courier_geo: "Нет геопозиции курьера",
};

export const USER_STATUS_LABELS: Record<string, string> = {
  active: "Активен",
  pending: "Ожидает проверки",
  blocked: "Заблокирован",
  rejected: "Отклонён",
};

export const PARTNER_STATUS_LABELS: Record<string, string> = {
  active: "Активен",
  pending: "Ожидает проверки",
  blocked: "Заблокирован",
  rejected: "Отклонён",
};

/** Классы чёрно-белых статусных тегов: активные — залитые, остальные — контурные/серые. */
export function moderationStatusTagClass(status: string): string {
  if (status === "active") return "mono-tag mono-tag--solid";
  if (status === "blocked" || status === "rejected") {
    return "mono-tag mono-tag--muted";
  }
  return "mono-tag";
}

export function orderStatusLabel(status: string): string {
  return STATUS_LABELS[status as OrderStatus] ?? status;
}

export function initiatorLabel(initiator: string): string {
  return INITIATOR_LABELS[initiator as Initiator] ?? initiator;
}

export function problemReasonLabel(reason: string): string {
  return PROBLEM_REASON_LABELS[reason] ?? reason;
}
