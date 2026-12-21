import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  clearTokens,
  getRefreshToken,
  getTokens,
  setTokens,
  setUnauthorizedHandler,
} from "../api/client";
import { fetchMe, loginRequest, logoutRequest } from "../api/admin";
import type { MeResponse } from "../api/types";

type AuthContextValue = {
  user: MeResponse | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<MeResponse | null>(null);
  const [ready, setReady] = useState(false);

  // Любой 401 из api/client сбрасывает токены и уведомляет провайдер.
  useEffect(() => setUnauthorizedHandler(() => setUser(null)), []);

  useEffect(() => {
    let cancelled = false;

    async function bootstrap() {
      if (!getTokens()) {
        setReady(true);
        return;
      }
      try {
        const me = await fetchMe();
        if (cancelled) return;
        if (me.role !== "admin") {
          clearTokens();
          setUser(null);
        } else {
          setUser(me);
        }
      } catch {
        if (!cancelled) {
          clearTokens();
          setUser(null);
        }
      } finally {
        if (!cancelled) setReady(true);
      }
    }

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const tokens = await loginRequest(email, password);
    setTokens({ access: tokens.access_token, refresh: tokens.refresh_token });
    try {
      const me = await fetchMe();
      if (me.role !== "admin") {
        // Токены уже в памяти — убираем и отзываем refresh.
        const refresh = getRefreshToken();
        clearTokens();
        if (refresh) {
          void logoutRequest(refresh).catch(() => undefined);
        }
        throw new Error("Доступ к панели разрешён только администраторам");
      }
      setUser(me);
    } catch (error) {
      clearTokens();
      throw error;
    }
  }, []);

  const logout = useCallback(async () => {
    const refresh = getRefreshToken();
    clearTokens();
    setUser(null);
    if (refresh) {
      try {
        await logoutRequest(refresh);
      } catch {
        // Выход локально уже выполнен — ошибку отзыва refresh не показываем.
      }
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ user, ready, login, logout }),
    [user, ready, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
