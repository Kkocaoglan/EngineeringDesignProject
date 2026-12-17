import { useEffect, useRef, useState } from "react";
import type { AlertEventPayload, OrderEventPayload } from "../utils/notifications";

export type MarketStatus =
  | "Canlı bağlantı aktif"
  | "Canlı veri alınamıyor"
  | "Yeniden bağlanıyor..."
  | "Bağlantı hatası"
  | "Bağlanıyor..."
  | "Piyasa verisi alınamadı";

export type QuoteUpdate = {
  symbol: string;
  bid: string;
  ask: string;
  received_at: string;
};

export type MarketStatusEvent = {
  state: "HEALTHY" | "DOWN";
  source?: string;
  symbols_closed?: string[];
};

type StreamHandlers = {
  onQuote?: (quotes: QuoteUpdate[]) => void;
  onPortfolioUpdated?: (payload: unknown) => void;
  onAlertTriggered?: (alert: AlertEventPayload) => void;
  onOrderUpdated?: (order: OrderEventPayload) => void;
  onStateChange?: (state: SharedStreamState) => void;
};

export type SharedStreamState = {
  status: MarketStatus;
  symbolsClosed: string[];
  hasMarketStatus: boolean;
  source: string | null;
};

/**
 * Sekme başına tek paylaşılan SSE (`/api/stream`) bağlantısı.
 * Tüm bileşenler (Navbar, Market, Portfolio, LiveNotifications) aynı EventSource'u paylaşır.
 */
const SSE_RECONNECT_BASE_MS = 1000;
const SSE_RECONNECT_MAX_MS = 10000;

let sharedEventSource: EventSource | null = null;
let sharedHasServerStatus = false;
let sharedAuthKey: string | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let reconnectAttempt = 0;
const subscribers = new Set<StreamHandlers>();

let sharedState: SharedStreamState = {
  status: "Bağlanıyor...",
  symbolsClosed: [],
  hasMarketStatus: false,
  source: null,
};

function emitState() {
  for (const sub of subscribers) {
    sub.onStateChange?.(sharedState);
  }
}

function clearReconnectTimer() {
  if (reconnectTimer !== null) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

function scheduleReconnect() {
  if (subscribers.size === 0 || reconnectTimer !== null) return;
  const delayMs = Math.min(SSE_RECONNECT_BASE_MS * 2 ** reconnectAttempt, SSE_RECONNECT_MAX_MS);
  reconnectAttempt += 1;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    if (subscribers.size === 0 || sharedEventSource) return;
    sharedState = {
      ...sharedState,
      status: "Yeniden bağlanıyor...",
      hasMarketStatus: false,
    };
    emitState();
    openSharedEventSource();
  }, delayMs);
}

function closeSharedEventSource() {
  clearReconnectTimer();
  reconnectAttempt = 0;
  if (sharedEventSource) {
    sharedEventSource.close();
    sharedEventSource = null;
  }
  sharedHasServerStatus = false;
}

function openSharedEventSource() {
  if (sharedEventSource || typeof EventSource === "undefined") return;
  clearReconnectTimer();
  sharedHasServerStatus = false;
  const es = new EventSource("/api/stream", { withCredentials: true });
  sharedEventSource = es;

  es.onopen = () => {
    if (sharedEventSource !== es) return;
    reconnectAttempt = 0;
    clearReconnectTimer();
    if (!sharedHasServerStatus) {
      sharedState = { ...sharedState, status: "Canlı bağlantı aktif" };
      emitState();
    }
  };

  es.addEventListener("quote", (e) => {
    if (sharedEventSource !== es) return;
    try {
      const quotes: QuoteUpdate[] = JSON.parse((e as MessageEvent).data);
      for (const sub of subscribers) {
        sub.onQuote?.(quotes);
      }
    } catch {
      /* bozuk mesaj */
    }
  });

  es.addEventListener("market_status", (e) => {
    if (sharedEventSource !== es) return;
    try {
      const s: MarketStatusEvent = JSON.parse((e as MessageEvent).data);
      sharedHasServerStatus = true;
      const isHealthy = s.state === "HEALTHY";
      sharedState = {
        status: isHealthy ? "Canlı bağlantı aktif" : "Canlı veri alınamıyor",
        hasMarketStatus: isHealthy,
        symbolsClosed: Array.isArray(s.symbols_closed) ? s.symbols_closed : [],
        source: typeof s.source === "string" ? s.source : sharedState.source,
      };
      emitState();
    } catch {
      /* bozuk mesaj */
    }
  });

  es.addEventListener("portfolio_updated", (e) => {
    if (sharedEventSource !== es) return;
    try {
      const payload = JSON.parse((e as MessageEvent).data);
      for (const sub of subscribers) {
        sub.onPortfolioUpdated?.(payload);
      }
    } catch {
      /* bozuk mesaj */
    }
  });

  es.addEventListener("alert_triggered", (e) => {
    if (sharedEventSource !== es) return;
    try {
      const alert = JSON.parse((e as MessageEvent).data) as AlertEventPayload;
      for (const sub of subscribers) {
        sub.onAlertTriggered?.(alert);
      }
    } catch {
      /* bozuk mesaj */
    }
  });

  es.addEventListener("order_updated", (e) => {
    if (sharedEventSource !== es) return;
    try {
      const order = JSON.parse((e as MessageEvent).data) as OrderEventPayload;
      for (const sub of subscribers) {
        sub.onOrderUpdated?.(order);
      }
    } catch {
      /* bozuk mesaj */
    }
  });

  es.onerror = () => {
    if (sharedEventSource !== es) return;
    sharedHasServerStatus = false;
    const isClosed = es.readyState === EventSource.CLOSED;
    sharedState = {
      ...sharedState,
      status: isClosed ? "Bağlantı hatası" : "Yeniden bağlanıyor...",
      hasMarketStatus: false,
    };
    emitState();
    if (isClosed) {
      es.close();
      sharedEventSource = null;
      scheduleReconnect();
    }
  };
}

/** Oturum kullanıcısı değiştiğinde çerezli yeni akış için bağlantıyı tazeler. */
export function syncStreamAuth(userId: string | null) {
  if (sharedAuthKey === userId) return;
  sharedAuthKey = userId;
  if (sharedEventSource || reconnectTimer !== null) {
    closeSharedEventSource();
    if (subscribers.size > 0) {
      openSharedEventSource();
    }
  }
}

export function subscribeSharedStream(handlers: StreamHandlers): () => void {
  subscribers.add(handlers);
  if (!sharedEventSource) {
    openSharedEventSource();
  }
  return () => {
    subscribers.delete(handlers);
    if (subscribers.size === 0) {
      closeSharedEventSource();
      sharedState = {
        status: "Bağlanıyor...",
        symbolsClosed: [],
        hasMarketStatus: false,
        source: sharedState.source,
      };
    }
  };
}

export function setMarketSource(value: string) {
  if (sharedState.source !== value) {
    sharedState = { ...sharedState, source: value };
    emitState();
  }
}

export function useMarketSource(): string | null {
  const [source, setSource] = useState<string | null>(() => sharedState.source);

  useEffect(() => {
    return subscribeSharedStream({
      onStateChange: (next) => setSource(next.source),
    });
  }, []);

  return source;
}

export function useReplayMode(): boolean {
  const source = useMarketSource();
  return source === "replay";
}

export function usePortfolioStream<T>(onPortfolioUpdated: (data: T) => void) {
  const cbRef = useRef(onPortfolioUpdated);

  useEffect(() => {
    cbRef.current = onPortfolioUpdated;
  }, [onPortfolioUpdated]);

  useEffect(() => {
    return subscribeSharedStream({
      onPortfolioUpdated: (payload) => cbRef.current(payload as T),
    });
  }, []);
}

export function useLiveStream(onQuote?: (quotes: QuoteUpdate[]) => void) {
  const [streamState, setStreamState] = useState<SharedStreamState>(() => sharedState);
  const isReplay = streamState.source === "replay";
  const onQuoteRef = useRef(onQuote);

  useEffect(() => {
    onQuoteRef.current = onQuote;
  }, [onQuote]);

  useEffect(() => {
    return subscribeSharedStream({
      onQuote: (quotes) => onQuoteRef.current?.(quotes),
      onStateChange: (next) => setStreamState(next),
    });
  }, []);

  const setStatus = (nextStatus: MarketStatus) => {
    sharedState = { ...sharedState, status: nextStatus };
    emitState();
  };

  const isLive = streamState.status === "Canlı bağlantı aktif";

  return {
    status: streamState.status,
    isLive,
    symbolsClosed: streamState.symbolsClosed,
    hasMarketStatus: streamState.hasMarketStatus,
    isReplay,
    setStatus,
  };
}
