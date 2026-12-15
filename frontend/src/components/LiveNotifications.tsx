import { useEffect, useRef, useState, type FC } from "react";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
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

  useEffect(() => {
    enRef.current = lang === "en";
  }, [lang]);

  useEffect(() => {
    refreshMeRef.current = refreshMe;
  }, [refreshMe]);

  useEffect(() => {
    if (!user) return;
    let alive = true;
    const es = new EventSource("/api/stream", { withCredentials: true });

    const pushToast = (dedupKey: string, kind: "alert" | "order", text: string) => {
      if (seenKeysRef.current.has(dedupKey)) return;
      seenKeysRef.current.add(dedupKey);
      const id = `${dedupKey}-${Date.now()}`;
      setToasts((prev) => [...prev.slice(-4), { id, kind, text }]);
      setTimeout(() => {
        if (alive) {
          setToasts((prev) => prev.filter((t) => t.id !== id));
        }
      }, 8000);
    };

    es.addEventListener("alert_triggered", (e) => {
      if (!alive) return;
      try {
        const alert = JSON.parse((e as MessageEvent).data) as AlertEventPayload;
        const text = formatAlertNotification(alert, enRef.current);
        pushToast(`alert:${alert.id}`, "alert", text);
        window.dispatchEvent(new CustomEvent(ALERT_TRIGGERED_EVENT, { detail: alert }));
        if (typeof Notification !== "undefined" && Notification.permission === "granted") {
          new Notification(enRef.current ? "Price Alert" : "Fiyat Alarmı", { body: text });
        }
      } catch {
        /* bozuk mesaj */
      }
    });

    es.addEventListener("order_updated", (e) => {
      if (!alive) return;
      try {
        const order = JSON.parse((e as MessageEvent).data) as OrderEventPayload;
        const text = formatOrderUpdateNotification(order, enRef.current);
        pushToast(`order:${order.order_id}:${order.status}`, "order", text);
        window.dispatchEvent(new CustomEvent(ORDER_UPDATED_EVENT, { detail: order }));
        refreshMeRef.current();
      } catch {
        /* bozuk mesaj */
      }
    });

    return () => {
      alive = false;
      es.close();
    };
  }, [user]);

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
            onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
            aria-label="Kapat"
          >
            ×
          </button>
        </div>
      ))}
    </div>
  );
};
