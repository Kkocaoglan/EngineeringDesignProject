import { useEffect, useRef, useState, type FC } from "react";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
import { subscribeSharedStream, syncStreamAuth } from "../hooks/useLiveStream";
import {
  formatAlertNotification,
  formatOrderUpdateNotification,
  type AlertEventPayload,
  type OrderEventPayload,
} from "../utils/notifications";

export const ALERT_TRIGGERED_EVENT = "app:alert_triggered";
export const ORDER_UPDATED_EVENT = "app:order_updated";

type ToastItem = {
  id: string;
  kind: "alert" | "order";
  text: string;
};

export const LiveNotifications: FC = () => {
  const { user, refreshMe } = useAuth();
  const { lang } = useLanguage();
  const enRef = useRef(lang === "en");
  const refreshMeRef = useRef(refreshMe);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const seenKeysRef = useRef<Set<string>>(new Set());
  const timersRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  const userId = user?.id ?? null;

  useEffect(() => {
    enRef.current = lang === "en";
  }, [lang]);

  useEffect(() => {
    refreshMeRef.current = refreshMe;
  }, [refreshMe]);

  // Tüm zamanlayıcıları yalnızca bileşen unmount olurken temizle
  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      for (const timer of timers.values()) {
        clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  useEffect(() => {
    syncStreamAuth(userId);
    if (!userId) return;

    const dismissToast = (id: string) => {
      const existingTimer = timersRef.current.get(id);
      if (existingTimer) {
        clearTimeout(existingTimer);
        timersRef.current.delete(id);
      }
      setToasts((prev) => prev.filter((t) => t.id !== id));
    };

    const pushToast = (dedupKey: string, kind: "alert" | "order", text: string) => {
      if (seenKeysRef.current.has(dedupKey)) return;
      seenKeysRef.current.add(dedupKey);
      const id = `${dedupKey}-${Date.now()}`;
      setToasts((prev) => [...prev.slice(-4), { id, kind, text }]);
      const timer = setTimeout(() => dismissToast(id), 8000);
      timersRef.current.set(id, timer);
    };

    return subscribeSharedStream({
      onAlertTriggered: (alert: AlertEventPayload) => {
        const text = formatAlertNotification(alert, enRef.current);
        pushToast(`alert:${alert.id}`, "alert", text);
        window.dispatchEvent(new CustomEvent(ALERT_TRIGGERED_EVENT, { detail: alert }));
        if (typeof Notification !== "undefined" && Notification.permission === "granted") {
          new Notification(enRef.current ? "Price Alert" : "Fiyat Alarmı", { body: text });
        }
      },
      onOrderUpdated: (order: OrderEventPayload) => {
        const text = formatOrderUpdateNotification(order, enRef.current);
        pushToast(`order:${order.order_id}:${order.status}`, "order", text);
        window.dispatchEvent(new CustomEvent(ORDER_UPDATED_EVENT, { detail: order }));
        refreshMeRef.current();
      },
    });
  }, [userId]);

  const handleClose = (id: string) => {
    const timer = timersRef.current.get(id);
    if (timer) {
      clearTimeout(timer);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((x) => x.id !== id));
  };

  if (toasts.length === 0) return null;

  return (
    <div className="toast-container" aria-live="polite">
      {toasts.map((t) => (
        <div
          key={t.id}
          role="status"
          data-testid="toast-notification"
          className={`toast-card toast-${t.kind}`}
        >
          <span className="toast-text">{t.text}</span>
          <button
            type="button"
            className="toast-close-btn"
            onClick={() => handleClose(t.id)}
            aria-label={lang === "en" ? "Close" : "Kapat"}
          >
            ×
          </button>
        </div>
      ))}
    </div>
  );
};
