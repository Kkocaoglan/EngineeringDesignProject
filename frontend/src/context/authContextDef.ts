import { createContext } from "react";
import { ApiError, type UserInfo } from "../api/client";

export interface AuthContextType {
  user: UserInfo | null;
  loading: boolean;
  login: (email: string, pass: string) => Promise<void>;
  register: (email: string, pass: string, username?: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
}

/**
 * Yalnızca sunucu oturumu açıkça reddettiğinde (401/403) kullanıcı oturumu temizlenir.
 * Ağ kopması (status 0) veya geçici 5xx hatalarında mevcut oturum korunur (#175).
 */
export function shouldClearSessionOnError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 401 || err.status === 403);
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined);
