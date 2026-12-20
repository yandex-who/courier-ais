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
  // Та же проверка, что на сервере: длина >= PASSWORD_MIN_LENGTH и обязательно буквы и цифры
  password: z
    .string()
    .min(8, "Пароль не короче 8 символов")
    .max(128, "Не длиннее 128 символов")
    .regex(/[A-Za-zА-Яа-я]/, "Пароль должен содержать хотя бы одну букву")
    .regex(/\d/, "Пароль должен содержать хотя бы одну цифру"),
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

// Форма заказа (АК-8): вес 0,1–30 кг, размер S/M/L, телефон получателя +7XXXXXXXXXX, комментарий до 1000.
const WEIGHT_ERROR = "Вес — число от 0,1 до 30 кг";
// Только цифры с необязательной дробной частью («2,5», «2.5»): без «1e1», «0x10», «-3» и пробелов внутри
const WEIGHT_RE = /^\d+([.,]\d+)?$/;
export const orderFormSchema = z.object({
  pickup: z.string().trim().min(1, "Укажите адрес забора").max(200, "Не длиннее 200 символов"),
  dropoff: z.string().trim().min(1, "Укажите адрес доставки").max(200, "Не длиннее 200 символов"),
  size: z.enum(["S", "M", "L"]),
  // вводится строкой, допускаем запятую: «2,5» → 2.5
  weight: z
    .string()
    .trim()
    .min(1, "Укажите вес")
    .regex(WEIGHT_RE, WEIGHT_ERROR)
    .transform((v) => Number(v.replace(",", ".")))
    .pipe(z.number(WEIGHT_ERROR).min(0.1, WEIGHT_ERROR).max(30, WEIGHT_ERROR)),
  fragile: z.boolean(),
  recipientName: z.string().trim().min(1, "Укажите имя получателя").max(100, "Не длиннее 100 символов"),
  recipientPhone: phoneSchema,
  comment: z.string().trim().max(1000, "Не длиннее 1000 символов"),
});

/** Вес из строки поля ввода или null, если это не число в допустимых границах */
export function parseWeight(raw: string): number | null {
  const text = raw.trim();
  if (!WEIGHT_RE.test(text)) return null;
  const v = Number(text.replace(",", "."));
  return v >= 0.1 && v <= 30 ? v : null;
}
