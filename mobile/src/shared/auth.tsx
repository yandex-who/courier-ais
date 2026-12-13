import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import * as SecureStore from "expo-secure-store";
import { api, Schemas } from "./api";
import { ApiError, setAuthHooks, setTokens, Tokens } from "./api/client";

const ACCESS_KEY = "access_token";
const REFRESH_KEY = "refresh_token";

type User = Schemas["MeResponse"];

/** Только для проверки на моках (DevRoleBar): подменяет роль и статус в приложении */
export type DevView = "client" | "courier" | "courier_pending";

type AuthState = {
  status: "loading" | "signedOut" | "signedIn";
  user: User | null;
  /** Сообщение на экране входа, например «Сессия истекла» */
  notice: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  setDevView: (view: DevView | null) => void;
};

const AuthContext = createContext<AuthState>({
  status: "loading",
  user: null,
  notice: null,
  signIn: async () => {},
  signOut: async () => {},
  setDevView: () => {},
});

async function saveTokens(tokens: Tokens) {
  try {
    await SecureStore.setItemAsync(ACCESS_KEY, tokens.access);
    await SecureStore.setItemAsync(REFRESH_KEY, tokens.refresh);
  } catch {
    // хранилище недоступно — вход будет действовать до закрытия приложения
  }
}

async function clearStoredTokens() {
  try {
    await SecureStore.deleteItemAsync(ACCESS_KEY);
    await SecureStore.deleteItemAsync(REFRESH_KEY);
  } catch {
    // нечего удалять или хранилище недоступно
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [devView, setDevView] = useState<DevView | null>(null);

  // Удалить оба токена (память + secure-store) и вернуть на экран входа
  const dropSession = useCallback(async (message: string | null) => {
    setTokens(null);
    setUser(null);
    setDevView(null);
    setNotice(message);
    setStatus("signedOut");
    await clearStoredTokens();
  }, []);

  // Клиент API сам делает refresh по 401; сюда приходят только итоги
  useEffect(() => {
    setAuthHooks({
      onTokens: (tokens) => void saveTokens(tokens),
      onSessionLost: () => void dropSession("Сессия истекла. Войдите снова"),
    });
    return () => setAuthHooks({});
  }, [dropSession]);

  // Восстановление входа при старте
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const access = await SecureStore.getItemAsync(ACCESS_KEY);
        const refresh = await SecureStore.getItemAsync(REFRESH_KEY);
        if (!access || !refresh) {
          // нет пары (в том числе остался только токен старой версии приложения) — входим заново
          if (access || refresh) await clearStoredTokens();
          if (!cancelled) setStatus("signedOut");
          return;
        }
        setTokens({ access, refresh });
        const me = await api.me(); // протухший access продлится сам
        if (cancelled) return;
        setUser(me);
        setStatus("signedIn");
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ApiError && e.status === 401) return; // сессия потеряна — уже обработано
        if (e instanceof ApiError && e.status === 0) {
          // сети нет: токены на диске не трогаем, просим войти позже
          setTokens(null);
          setNotice("Нет связи с сервером");
          setStatus("signedOut");
          return;
        }
        await dropSession(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [dropSession]);

  const signIn = useCallback(async (email: string, password: string) => {
    setNotice(null);
    let tokens: Tokens;
    try {
      const res = await api.login({ email, password });
      tokens = { access: res.access_token, refresh: res.refresh_token };
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) throw new ApiError(401, "Неверный email или пароль");
      throw e;
    }
    setTokens(tokens);
    try {
      const me = await api.me(); // роль и статус берём из профиля: в ответе логина их нет
      await saveTokens(tokens);
      setUser(me);
      setStatus("signedIn");
    } catch (e) {
      setTokens(null);
      throw e;
    }
  }, []);

  const signOut = useCallback(async () => {
    try {
      await api.logout(); // best effort: токены всё равно удаляем локально
    } catch {
      // ignore
    }
    await dropSession(null);
  }, [dropSession]);

  const effectiveUser = useMemo(() => {
    if (!user || !devView) return user;
    if (devView === "client") return { ...user, role: "client" as const, status: "active" };
    if (devView === "courier") return { ...user, role: "courier" as const, status: "active" };
    return { ...user, role: "courier" as const, status: "pending" };
  }, [user, devView]);

  const value = useMemo(
    () => ({ status, user: effectiveUser, notice, signIn, signOut, setDevView }),
    [status, effectiveUser, notice, signIn, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
