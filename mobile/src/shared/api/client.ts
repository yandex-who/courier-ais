import { API_URL } from "../config";

export class ApiError extends Error {
  readonly status: number; // 0 — сети нет

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

let accessToken: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

/** Единый обработчик 401: AuthProvider удаляет токен и возвращает на экран входа. */
export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler;
}

function messageFrom(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (status === 422) return "Проверьте введённые данные";
  if (status === 403) return "Недостаточно прав"; // 403 ≠ 401: сессию не сбрасываем
  if (status === 404) return "Не найдено";
  if (status === 409) return "Действие уже недоступно: данные изменились";
  if (status >= 500) return "Ошибка сервера, попробуйте позже";
  return `Ошибка ${status}`;
}

type Options = {
  body?: unknown;
  query?: Record<string, string | number | undefined>;
  auth?: boolean; // false — без токена (вход, регистрация)
};

export async function request<T>(method: string, path: string, options: Options = {}): Promise<T> {
  const { body, query, auth = true } = options;

  let url = `${API_URL}${path}`;
  if (query) {
    const qs = Object.entries(query)
      .filter(([, v]) => v !== undefined)
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
      .join("&");
    if (qs) url += `?${qs}`;
  }

  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        ...(auth && accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Нет связи с сервером");
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!res.ok) {
    if (res.status === 401 && auth && accessToken) onUnauthorized?.();
    throw new ApiError(res.status, messageFrom(res.status, data));
  }
  return data as T;
}
