import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import * as SecureStore from "expo-secure-store";
import { api, Schemas } from "./api";
import { ApiError, setAccessToken, setUnauthorizedHandler } from "./api/client";
import type { Role } from "./domain";

const TOKEN_KEY = "access_token";

type User = Schemas["MeResponse"];

type AuthState = {
  status: "loading" | "signedOut" | "signedIn";
  user: User | null;
  /** Сообщение на экране входа, например «Сессия истекла» */
  notice: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  /** Только для проверки на моках (DevRoleBar): подменяет роль в приложении */
  setDevRole: (role: Role | null) => void;
};

const AuthContext = createContext<AuthState>({
  status: "loading",
  user: null,
  notice: null,
  signIn: async () => {},
  signOut: async () => {},
  setDevRole: () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [devRole, setDevRole] = useState<Role | null>(null);

  // Удалить токен (память + secure-store) и вернуть на экран входа
  const dropSession = useCallback(async (message: string | null) => {
    setAccessToken(null);
    setUser(null);
    setDevRole(null);
    setNotice(message);
    setStatus("signedOut");
    try {
      await SecureStore.deleteItemAsync(TOKEN_KEY);
    } catch {
      // хранилище недоступно — токен в памяти уже сброшен
    }
  }, []);

  // Единый обработчик 401 (403 сюда не попадает)
  useEffect(() => {
    setUnauthorizedHandler(() => {
      void dropSession("Сессия истекла. Войдите снова");
    });
    return () => setUnauthorizedHandler(null);
  }, [dropSession]);

  // Восстановление входа при старте
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const saved = await SecureStore.getItemAsync(TOKEN_KEY);
        if (!saved) {
          if (!cancelled) setStatus("signedOut");
          return;
        }
        setAccessToken(saved);
        const me = await api.me();
        if (cancelled) return;
        setUser(me);
        setStatus("signedIn");
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ApiError && e.status === 401) return; // уже обработано обработчиком 401
        if (e instanceof ApiError && e.status === 0) {
          // сети нет: токен не трогаем, просим войти позже
          setAccessToken(null);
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
    let token: string;
    try {
      token = (await api.login({ email, password })).access_token;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) throw new ApiError(401, "Неверный email или пароль");
      throw e;
    }
    setAccessToken(token);
    try {
      const me = await api.me(); // роль берём из профиля: в ответе логина её нет
      await SecureStore.setItemAsync(TOKEN_KEY, token);
      setUser(me);
      setStatus("signedIn");
    } catch (e) {
      setAccessToken(null);
      throw e;
    }
  }, []);

  const signOut = useCallback(async () => {
    try {
      await api.logout(); // best effort: токен всё равно удаляем локально
    } catch {
      // ignore
    }
    await dropSession(null);
  }, [dropSession]);

  const effectiveUser = useMemo(() => (user && devRole ? { ...user, role: devRole } : user), [user, devRole]);

  const value = useMemo(
    () => ({ status, user: effectiveUser, notice, signIn, signOut, setDevRole }),
    [status, effectiveUser, notice, signIn, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
