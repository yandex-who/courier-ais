import { API_URL } from "../config";

export class ApiError extends Error {
  readonly status: number; // 0 — сети нет или сервер недоступен

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export type Tokens = { access: string; refresh: string };

type AuthHooks = {
  /** Пара токенов обновилась (refresh): сохранить на диск */
  onTokens?: (tokens: Tokens) => void;
  /** Сессию не удалось продлить: удалить токены и вернуть на экран входа */
  onSessionLost?: () => void;
};

let tokens: Tokens | null = null;
let hooks: AuthHooks = {};

export function setTokens(next: Tokens | null) {
  tokens = next;
}

/** Refresh-токен текущей сессии: по контракту он обязателен в теле POST /v1/auth/logout. */
export function getRefreshToken(): string | null {
  return tokens?.refresh ?? null;
}

/** Access-токен текущей сессии: нужен там, где запрос идёт мимо request (WebSocket-трекинг). */
export function getAccessToken(): string | null {
  return tokens?.access ?? null;
}

export function setAuthHooks(next: AuthHooks) {
  hooks = next;
}

// Эти пути никогда не обновляют токен по 401: у входа и refresh «401» значит «отказ», а не «протух токен»,
// а ради выхода из системы продлевать сессию бессмысленно.
const NO_REFRESH_PATHS = ["/v1/auth/login", "/v1/auth/refresh", "/v1/auth/logout"];

const SESSION_EXPIRED = "Сессия истекла. Войдите снова";
const UNAVAILABLE = "Нет связи с сервером";

// 409 настоящего core: тело {code, current_status, reason}, reason по-английски — показываем свой текст по code.
// Остальные 409 (например, дубликат email/телефона при регистрации) несут русский detail — показываем его как есть.
const CONFLICT_TEXT: Record<string, string> = {
  order_not_refusable: "Отказаться уже нельзя: заказ забран",
  order_not_editable: "Заказ уже забран, изменить его нельзя",
  invalid_transition: "Недопустимый переход статуса: данные изменились",
  courier_off_shift: "Вы не на смене",
  courier_limit_reached: "Достигнут лимит активных заказов",
  order_not_assignable: "Заказ уже нельзя назначить",
};

function messageFrom(status: number, body: unknown): string {
  const b = body as { detail?: unknown; code?: unknown } | null;
  // 403/404/5xx: detail настоящего сервера — английский технический текст, пользователю его не показываем
  if (status === 403) return "Недостаточно прав"; // 403 ≠ 401: сессию не сбрасываем
  if (status === 404) return "Не найдено";
  if (status >= 500) return "Ошибка сервера, попробуйте позже";
  if (status === 409 && typeof b?.code === "string" && CONFLICT_TEXT[b.code]) return CONFLICT_TEXT[b.code];
  if (typeof b?.detail === "string") return b.detail;
  if (status === 422) return "Проверьте введённые данные";
  if (status === 409) return "Действие уже недоступно: данные изменились";
  return `Ошибка ${status}`;
}

// ---------- refresh: один общий промис на все запросы ----------

type RefreshOutcome = "ok" | "rejected" | "unavailable";

let refreshing: Promise<RefreshOutcome> | null = null;

async function doRefresh(refreshToken: string): Promise<RefreshOutcome> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/v1/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  } catch {
    return "unavailable"; // сети нет — сессию не трогаем
  }
  if (res.status >= 500) return "unavailable";
  if (!res.ok) return "rejected"; // сервер отверг refresh-токен
  // Сессию уже сбросили (выход) или токены другие — не воскрешаем её
  if (!tokens || tokens.refresh !== refreshToken) return "rejected";

  try {
    const data = (await res.json()) as { access_token?: string; refresh_token?: string };
    if (!data.access_token || !data.refresh_token) return "rejected";
    tokens = { access: data.access_token, refresh: data.refresh_token };
    hooks.onTokens?.(tokens);
    return "ok";
  } catch {
    return "rejected";
  }
}

function refreshOnce(): Promise<RefreshOutcome> {
  if (!refreshing) {
    const refreshToken = tokens?.refresh;
    if (!refreshToken) return Promise.resolve("rejected");
    refreshing = doRefresh(refreshToken).finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

function loseSession() {
  if (!tokens) return; // уже сброшена другим запросом
  tokens = null;
  hooks.onSessionLost?.();
}

// ---------- запросы ----------

type Options = {
  body?: unknown;
  query?: Record<string, string | number | undefined>;
  auth?: boolean; // false — без токена (вход, регистрация)
};

export async function request<T>(method: string, path: string, options: Options = {}, retried = false): Promise<T> {
  const { body, query, auth = true } = options;
  const usedAccess = auth ? (tokens?.access ?? null) : null;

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
        ...(usedAccess ? { Authorization: `Bearer ${usedAccess}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, UNAVAILABLE);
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

  if (res.ok) return data as T;

  if (res.status === 401 && usedAccess && !NO_REFRESH_PATHS.includes(path)) {
    if (retried) {
      // после успешного refresh сервер снова сказал 401 — продлевать дальше нельзя
      loseSession();
      throw new ApiError(401, SESSION_EXPIRED);
    }

    let outcome: RefreshOutcome;
    if (!tokens) outcome = "rejected"; // сессию уже сбросил другой запрос
    else if (tokens.access !== usedAccess) outcome = "ok"; // токены уже обновил другой запрос — просто повторяем
    else outcome = await refreshOnce();

    if (outcome === "ok") return request<T>(method, path, options, true); // повтор ровно один раз
    if (outcome === "unavailable") throw new ApiError(0, UNAVAILABLE); // токены не трогаем
    loseSession();
    throw new ApiError(401, SESSION_EXPIRED);
  }

  throw new ApiError(res.status, messageFrom(res.status, data));
}
