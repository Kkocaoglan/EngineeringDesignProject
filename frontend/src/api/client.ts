/**
 * Merkezi API İstemcisi
 * - Tüm istekler Vite proxy üzerinden '/api' adresiyle iletilir.
 * - 'credentials: "include"' sayesinde oturum çerezleri (cookie) otomatik taşınır.
 * - Para ve miktar değerleri string formatında korunur (hassasiyet kaybını önlemek için).
 */

import type { AlertEventPayload, OrderEventPayload } from "../utils/notifications";

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export const ERROR_MESSAGES: Record<string, string> = {
  INVALID_CREDENTIALS: "E-posta veya şifre hatalı.",
  EMAIL_TAKEN: "Bu e-posta adresiyle kayıtlı bir hesap zaten var.",
  USERNAME_TAKEN: "Bu kullanıcı adı zaten kullanımda.",
  NOT_AUTHENTICATED: "Oturum süreniz dolmuş veya giriş yapmadınız.",
  INSUFFICIENT_FUNDS: "İşlem için yeterli bakiyeniz yok.",
  INSUFFICIENT_POSITION: "Satış için elinizde yeterli coin yok.",
  FILTER_VIOLATION: "Girilen miktar borsa kurallarına uymuyor.",
  DEPTH_EXCEEDED: "Piyasada bu fiyattan yeterli derinlik yok, daha küçük miktar deneyin.",
  QUOTE_STALE: "Piyasa fiyatı güncel değil. Lütfen biraz bekleyin.",
  PRICE_MOVED: "İşlem sırasında fiyat değişti. Önizlemeyi kontrol edip tekrar deneyin.",
  IDEMPOTENCY_KEY_REUSED: "Bu işlem zaten gönderilmiş.",
  BAD_CURSOR: "Sayfalama verisi geçersiz. Lütfen sayfayı yenileyin.",
  TOO_MANY_REQUESTS: "Çok fazla istek gönderdiniz, lütfen biraz bekleyin.",
  TOO_MANY_OPEN_ORDERS: "En fazla 20 açık emir oluşturabilirsiniz.",
  TOO_MANY_ALERTS: "En fazla 20 aktif fiyat alarmı kurabilirsiniz.",
  ORDER_NOT_OPEN: "Bu emir artık açık değil, iptal edilemez.",
  ORDER_NOT_FOUND: "Emir bulunamadı.",
  ALERT_NOT_FOUND: "Fiyat alarmı bulunamadı.",
  VALIDATION_ERROR: "Girilen bilgiler geçersiz.",
  PAYLOAD_TOO_LARGE: "İstek gövdesi çok büyük.",
};

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  // Başına '/api' ekle (örnek: '/auth/login' -> '/api/auth/login')
  const url = path.startsWith("/api")
    ? path
    : `/api${path.startsWith("/") ? "" : "/"}${path}`;

  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let res: Response;
  try {
    res = await fetch(url, {
      ...options,
      headers,
      credentials: "include", // Çerez tabanlı oturum için zorunlu
    });
  } catch {
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      "Sunucuya bağlanılamadı. Backend servisinin çalıştığından emin olun."
    );
  }

  // 204 No Content (içeriksiz başarılı cevap, örn: çıkış yapma)
  if (res.status === 204) {
    return null as T;
  }

  const data = await res.json().catch(() => null);

  if (!res.ok) {
    const code =
      data?.error?.code ??
      data?.code ??
      (res.status === 401 ? "NOT_AUTHENTICATED" : "UNKNOWN_ERROR");

    // Backend'in gönderdiği mesaj varsa onu kullan, yoksa haritadan eşleştir
    let message = data?.error?.message ?? data?.message;
    if (!message && data?.detail) {
      if (typeof data.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data.detail)) {
        message = data.detail.map((d: { msg?: string }) => d.msg || "Geçersiz alan").join(", ");
      }
    }

    // Bilinen hata kodlarında daima Türkçe harita kullanılır; bilinmeyen kodda sunucu mesajı gösterilir
    let finalMessage = ERROR_MESSAGES[code] || message;
    if (!finalMessage) {
      if (res.status >= 500 && !data) {
        finalMessage =
          "Backend sunucusuna ulaşılamıyor (port 8000 kapalı veya servis çalışmıyor). Lütfen backend'i başlatın.";
      } else {
        finalMessage = "Beklenmeyen bir hata meydana geldi.";
      }
    }
    throw new ApiError(res.status, code, finalMessage);
  }

  return data as T;
}

const RETRY_BACKOFF_MS = [1000, 2000, 4000];
const IDEMPOTENT_TIMEOUT_MS = 10_000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * Aynı Idempotency-Key ile POST isteği yapar; her denemede 10 sn zaman aşımı uygular.
 * 5xx, zaman aşımı veya ağ hatasında 1-2-4 sn bekleyerek aynı anahtarla tekrar dener.
 * 4xx kesin sonuçtur, tekrar denenmez.
 */
export async function postIdempotent<T>(
  path: string,
  body: object,
  idempotencyKey: string,
  onRetrying?: () => void,
  timeoutMs: number = IDEMPOTENT_TIMEOUT_MS
): Promise<T> {
  for (let i = 0; i <= RETRY_BACKOFF_MS.length; i++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      return await apiFetch<T>(path, {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
    } catch (err) {
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        throw err;
      }
      if (i === RETRY_BACKOFF_MS.length) {
        throw new ApiError(
          0,
          "UNKNOWN_OUTCOME",
          "İşlemin sonucu doğrulanamadı. Geçmiş sayfasından kontrol edip sonra tekrar deneyin."
        );
      }
      onRetrying?.();
      await sleep(RETRY_BACKOFF_MS[i]);
    } finally {
      clearTimeout(timer);
    }
  }
  throw new ApiError(0, "UNKNOWN_OUTCOME", "İşlemin sonucu doğrulanamadı.");
}

export type UserInfo = {
  id: string;
  email: string;
  username?: string | null;
  cash?: string;
  available_cash?: string;
};

export type TransferItem = {
  entry_id: string;
  kind: "DEPOSIT" | "WITHDRAW";
  amount: string;
  created_at: string;
};

export type TransferResponse = TransferItem & {
  cash_after: string;
};

export type PortfolioPosition = {
  symbol: string;
  quantity: string;
  avg_cost: string;
  market_value: string;
  unrealized_pnl: string;
};

export type PortfolioResponse = {
  cash: string;
  equity: string;
  realized_pnl: string;
  unrealized_pnl: string;
  net_deposits?: string;
  stale?: boolean;
  valued_at: string;
  positions: PortfolioPosition[];
};

export type OpenOrder = OrderEventPayload;
export type PriceAlert = AlertEventPayload;

export const api = {
  // Kimlik doğrulama işlemleri
  register: (email: string, password: string, username?: string) => {
    const cleanedUsername = username?.trim();
    const payload = cleanedUsername
      ? { email, password, username: cleanedUsername }
      : { email, password };
    return apiFetch<UserInfo>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  login: (email: string, password: string) =>
    apiFetch<UserInfo>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  logout: () =>
    apiFetch<null>("/auth/logout", {
      method: "POST",
    }),

  me: () =>
    apiFetch<UserInfo>("/me", {
      method: "GET",
    }),

  // Cüzdan: sanal para yatırma / çekme (#122)
  deposit: (amount: string, idempotencyKey: string, onRetrying?: () => void) =>
    postIdempotent<TransferResponse>("/account/deposit", { amount }, idempotencyKey, onRetrying),

  withdraw: (amount: string, idempotencyKey: string, onRetrying?: () => void) =>
    postIdempotent<TransferResponse>("/account/withdraw", { amount }, idempotencyKey, onRetrying),

  transfers: () =>
    apiFetch<TransferItem[]>("/account/transfers", {
      method: "GET",
    }),

  // Portföy (#160 — Sat sekmesinde eldeki miktar için)
  getPortfolio: () =>
    apiFetch<PortfolioResponse>("/portfolio", {
      method: "GET",
    }),

  // Açık emirler (#122)
  listOrders: (status: "OPEN" | "FILLED" | "CANCELLED" | "REJECTED" = "OPEN") =>
    apiFetch<OpenOrder[]>(`/orders?status=${status}`, {
      method: "GET",
    }),

  cancelOrder: (orderId: string) =>
    apiFetch<OpenOrder>(`/orders/${orderId}`, {
      method: "DELETE",
    }),

  // Fiyat alarmları (#122)
  listAlerts: () =>
    apiFetch<PriceAlert[]>("/alerts", {
      method: "GET",
    }),

  createAlert: (payload: { symbol: string; direction: "ABOVE" | "BELOW"; price: string }) =>
    apiFetch<PriceAlert>("/alerts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  cancelAlert: (id: string) =>
    apiFetch<PriceAlert>(`/alerts/${id}`, {
      method: "DELETE",
    }),

  clearTriggeredAlerts: () =>
    apiFetch<{ cleared: number }>("/alerts/triggered", {
      method: "DELETE",
    }),
};
