import { z } from "zod";

// Правила зеркалят серверные (core.json: RegisterRequest) и словарь данных (АК-5, АК-8).
// Пароль: сервер требует не меньше PASSWORD_MIN_LENGTH (по умолчанию 8; конфиг core допускает только ≥ 8),
// поэтому здесь 8 — та же нижняя граница, что в контракте.
export const emailSchema = z.string().trim().email("Некорректный email");
export const phoneSchema = z.string().regex(/^\+7\d{10}$/, "Телефон в формате +7XXXXXXXXXX");

export const loginSchema = z.object({
  email: emailSchema,
  password: z.string().min(1, "Введите пароль"),
});

export const registerSchema = z.object({
  name: z.string().trim().min(1, "Введите имя").max(100, "Не длиннее 100 символов"),
  email: emailSchema,
  phone: phoneSchema,
  password: z.string().min(8, "Пароль не короче 8 символов").max(128, "Не длиннее 128 символов"),
  role: z.enum(["client", "courier"]),
});

/** Первая ошибка по каждому полю: { email: "Некорректный email" } */
export function fieldErrors(issues: ReadonlyArray<{ path: readonly PropertyKey[]; message: string }>) {
  const out: Record<string, string> = {};
  for (const issue of issues) {
    const key = String(issue.path[0] ?? "form");
    if (!(key in out)) out[key] = issue.message;
  }
  return out;
}

// Причина отказа/отмены: непустая, до 500 символов (RefuseOrderRequest, CancelOrderRequest)
export const reasonSchema = z.string().trim().min(1, "Укажите причину").max(500, "Не длиннее 500 символов");
