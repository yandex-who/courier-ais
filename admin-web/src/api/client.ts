// HTTP-клиент админ-панели.
//
// Все запросы идут по относительным адресам (/v1/...): в разработке их
// проксирует Vite, в собранном виде — Nginx. Токены хранятся только в
// памяти модуля + localStorage (ключи admin-web.*); 401 сбрасывает сессию.

export type Tokens = {
  access: string;
  refresh: string;
};

const ACCESS_KEY = "admin-web.access_token";
const REFRESH_KEY = "admin-web.refresh_token";

function readStoredTokens(): Tokens | null {
  try {
    const access = window.localStorage.getItem(ACCESS_KEY);
    const refresh = window.localStorage.getItem(REFRESH_KEY);
    if (access && refresh) return { access, refresh };
  } catch {
    // localStorage недоступен (приватный режим/политики) — работаем только в памяти.
  }
  return null;
}

let tokens: Tokens | null = readStoredTokens();
let unauthorizedHandler: (() => void) | null = null;

export function getTokens(): Tokens | null {
  return tokens;
}

export function getAccessToken(): string | null {
  return tokens?.access ?? null;
}

export function getRefreshToken(): string | null {
  return tokens?.refresh ?? null;
}

export function setTokens(next: Tokens): void {
  tokens = next;
  try {
    window.localStorage.setItem(ACCESS_KEY, next.access);
    window.localStorage.setItem(REFRESH_KEY, next.refresh);
  } catch {
    // ignore
  }
}

export function clearTokens(): void {
  tokens = null;
  try {
    window.localStorage.removeItem(ACCESS_KEY);
    window.localStorage.removeItem(REFRESH_KEY);
  } catch {
    // ignore
  }
}

/** Подписка AuthProvider на потерю сессии (401). Возвращает функцию отписки. */
export function setUnauthorizedHandler(handler: () => void): () => void {
  unauthorizedHandler = handler;
  return () => {
    if (unauthorizedHandler === handler) unauthorizedHandler = null;
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly reason?: string;
  readonly detail?: string;
  readonly currentStatus?: string;

  constructor(
    status: number,
    message: string,
    extra?: { code?: string; reason?: string; detail?: string; currentStatus?: string },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = extra?.code;
    this.reason = extra?.reason;
    this.detail = extra?.detail;
    this.currentStatus = extra?.currentStatus;
  }
}

/** Эндпойнт отсутствует/выключен на сервере (404/405/501) — показываем мягкую заглушку. */
export function isEndpointUnavailable(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.status === 404 || error.status === 405 || error.status === 501)
  );
}

const CONFLICT_MESSAGES: Record<string, string> = {
  invalid_user_status: "Недопустимый статус пользователя",
  already_approved: "Заявка уже одобрена",
  cannot_block_admin: "Администратора нельзя заблокировать",
  not_a_courier: "Пользователь не является курьером",
  invalid_partner_status: "Недопустимый статус партнёра",
  courier_off_shift: "Курьер не на смене",
  courier_limit_reached: "У курьера достигнут лимит активных заказов",
  same_courier: "Заказ уже назначен этому курьеру",
  order_not_reassignable: "Заказ нельзя переназначить из текущего статуса",
  invalid_transition: "Недопустимый переход статуса заказа",
  order_not_editable: "Заказ уже нельзя изменить",
  order_not_refusable: "Отказаться от заказа уже нельзя",
  order_not_assignable: "Заказ уже нельзя назначить",
};

function normalizeDetail(detail: unknown): string | undefined {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object") {
          const obj = item as { msg?: unknown; loc?: unknown };
          if (typeof obj.msg === "string") {
            const loc = Array.isArray(obj.loc) ? obj.loc[obj.loc.length - 1] : null;
            return typeof loc === "string" || typeof loc === "number"
              ? `${loc}: ${obj.msg}`
              : obj.msg;
          }
        }
        return null;
      })
      .filter((v): v is string => Boolean(v));
    if (parts.length) return parts.join("; ");
  }
  return undefined;
}

type ErrorBody = {
  code?: unknown;
  reason?: unknown;
  detail?: unknown;
  current_status?: unknown;
};

function buildError(status: number, body: ErrorBody | null, isLogin = false): ApiError {
  const code = typeof body?.code === "string" ? body.code : undefined;
  const reason = typeof body?.reason === "string" ? body.reason : undefined;
  const detail = normalizeDetail(body?.detail);
  const currentStatus =
    typeof body?.current_status === "string" ? body.current_status : undefined;

  let message: string;
  if (status === 401) {
    message = isLogin ? "Неверный email или пароль" : "Сессия истекла. Войдите снова.";
  } else if (status === 403) {
    message = detail ? `Недостаточно прав: ${detail}` : "Недостаточно прав";
  } else if (status === 404) {
    message = detail ? `Не найдено: ${detail}` : "Не найдено";
  } else if (status === 409) {
    const mapped = code ? CONFLICT_MESSAGES[code] : undefined;
    if (mapped) {
      message = reason ? `${mapped} (${reason})` : mapped;
    } else {
      message = reason || detail || "Действие уже недоступно: данные изменились";
    }
  } else if (status === 422) {
    message = detail || "Проверьте введённые данные";
  } else if (status >= 500) {
    message = detail
      ? `Ошибка сервера (${status}): ${detail}`
      : `Ошибка сервера (${status}), попробуйте позже`;
  } else {
    message = detail || reason || `Ошибка ${status}`;
  }

  return new ApiError(status, message, {
    code,
    reason,
    detail,
    currentStatus,
  });
}

export type QueryValue = string | number | boolean | null | undefined;

export type RequestOptions = {
  body?: unknown;
  query?: Record<string, QueryValue>;
  /** false — без Authorization (вход, выход по refresh-токену). */
  auth?: boolean;
  /** Не дёргать обработчик 401 (например, logout). */
  skipUnauthorized?: boolean;
  signal?: AbortSignal;
};

function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  if (!query) return path;
  const entries = Object.entries(query).filter(([, v]) => v !== undefined && v !== null && v !== "");
  if (!entries.length) return path;
  const search = new URLSearchParams();
  for (const [key, value] of entries) {
    search.append(key, String(value));
  }
  return `${path}?${search.toString()}`;
}

function handleUnauthorized(): void {
  clearTokens();
  unauthorizedHandler?.();
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}

async function parseJsonSafe(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text };
  }
}

export async function request<T>(
  method: string,
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { body, query, auth = true, skipUnauthorized = false, signal } = options;
  const url = buildUrl(path, query);
  const access = auth ? getAccessToken() : null;

  let res: Response;
  try {
    res = await fetch(url, {
      method,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(access ? { Authorization: `Bearer ${access}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError(0, "Нет связи с сервером. Проверьте подключение и повторите.");
  }

  if (res.ok) {
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    if (!text) return undefined as T;
    try {
      return JSON.parse(text) as T;
    } catch {
      return text as T;
    }
  }

  const data = (await parseJsonSafe(res)) as ErrorBody | null;
  const isLogin = path === "/v1/auth/login";

  if (res.status === 401 && auth && !skipUnauthorized) {
    handleUnauthorized();
    throw buildError(401, data, false);
  }

  throw buildError(res.status, data, isLogin);
}

export function parseContentDisposition(header: string | null): string | null {
  if (!header) return null;
  const utf8 = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1].trim().replace(/^"|"$/g, ""));
    } catch {
      // fallthrough к обычному filename
    }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  return plain?.[1]?.trim() || null;
}

/** Скачивание с Bearer-токеном (для CSV-выгрузки). */
export async function requestBlob(
  path: string,
  query?: Record<string, QueryValue>,
  signal?: AbortSignal,
): Promise<{ blob: Blob; filename: string | null }> {
  const url = buildUrl(path, query);
  const access = getAccessToken();

  let res: Response;
  try {
    res = await fetch(url, {
      method: "GET",
      cache: "no-store",
      headers: {
        Accept: "text/csv, application/octet-stream",
        ...(access ? { Authorization: `Bearer ${access}` } : {}),
      },
      signal,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError(0, "Нет связи с сервером. Проверьте подключение и повторите.");
  }

  if (!res.ok) {
    const data = (await parseJsonSafe(res)) as ErrorBody | null;
    if (res.status === 401) {
      handleUnauthorized();
      throw buildError(401, data, false);
    }
    throw buildError(res.status, data, false);
  }

  const filename = parseContentDisposition(res.headers.get("Content-Disposition"));
  const blob = await res.blob();
  return { blob, filename };
}
