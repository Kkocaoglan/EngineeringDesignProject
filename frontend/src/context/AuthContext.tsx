import { useEffect, useRef, useState, type FC, type ReactNode } from "react";
import { api, type UserInfo } from "../api/client";
import { AuthContext, shouldClearSessionOnError } from "./authContextDef";

const REFRESH_RETRY_MS = 5000;

export const AuthProvider: FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const mountedRef = useRef(true);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const requestGenRef = useRef(0);

  const clearRetryTimer = () => {
    if (retryTimerRef.current !== null) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
  };

  // Kullanıcı oturumunu kontrol et; geçici ağ/5xx hatalarında oturumu düşürme (#175)
  const refreshMe = async () => {
    clearRetryTimer();
    const gen = ++requestGenRef.current;
    try {
      const data = await api.me();
      if (!mountedRef.current || gen !== requestGenRef.current) return;
      setUser(data);
    } catch (err) {
      if (!mountedRef.current || gen !== requestGenRef.current) return;
      if (shouldClearSessionOnError(err)) {
        setUser(null);
      } else {
        // Ağ hatası veya 5xx: mevcut kullanıcıyı koru, kısa süre sonra tekrar dene
        retryTimerRef.current = setTimeout(() => {
          retryTimerRef.current = null;
          if (mountedRef.current && gen === requestGenRef.current) {
            void refreshMe();
          }
        }, REFRESH_RETRY_MS);
      }
    } finally {
      if (mountedRef.current && gen === requestGenRef.current) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    void refreshMe();
    return () => {
      mountedRef.current = false;
      clearRetryTimer();
    };
  }, []);

  const login = async (email: string, pass: string) => {
    clearRetryTimer();
    requestGenRef.current += 1;
    const data = await api.login(email, pass);
    setUser(data);
    // Bakiye ve kullanıcı detaylarını tam almak için me() çağrısı yapalım
    await refreshMe();
  };

  const register = async (email: string, pass: string, username?: string) => {
    await api.register(email, pass, username);
  };

  const logout = async () => {
    clearRetryTimer();
    requestGenRef.current += 1;
    try {
      await api.logout();
    } finally {
      setUser(null);
    }
  };

  return (
    <AuthContext.Provider
      value={{ user, loading, login, register, logout, refreshMe }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export { useAuth } from "./useAuth";
