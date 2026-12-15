import { useState, type FC } from "react";
import Decimal from "decimal.js";
import { ApiError, api, type PriceAlert } from "../api/client";
import { useLanguage } from "../context/languageContextDef";
import { formatPrice } from "../utils/format";
import { digitsOf } from "../utils/orderPreview";

type AlertModalProps = {
  symbol: string;
  currentBid: string | null;
  onClose: () => void;
  onCreated: (alert: PriceAlert) => void;
};

export const AlertModal: FC<AlertModalProps> = ({
  symbol,
  currentBid,
  onClose,
  onCreated,
}) => {
  const { lang } = useLanguage();
  const en = lang === "en";

  const [direction, setDirection] = useState<"ABOVE" | "BELOW">("ABOVE");
  const [price, setPrice] = useState(() =>
    currentBid ? formatPrice(currentBid, digitsOf(symbol)) : ""
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const pair = symbol.replace("USDT", "/USDT");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setError("");

    const trimmed = price.trim();
    let parsed: Decimal;
    try {
      parsed = new Decimal(trimmed);
      if (parsed.lte(0)) {
        setError(en ? "Price must be greater than zero." : "Fiyat sıfırdan büyük olmalıdır.");
        return;
      }
    } catch {
      setError(en ? "Enter a valid price." : "Geçerli bir fiyat girin.");
      return;
    }

    // İlk alarm kurulurken tarayıcı bildirim izni iste (destekleniyorsa)
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      Notification.requestPermission().catch(() => {
        /* kullanıcı reddetti veya desteklenmiyor */
      });
    }

    setSubmitting(true);
    try {
      const created = await api.createAlert({
        symbol,
        direction,
        price: parsed.toFixed(8),
      });
      onCreated(created);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError(en ? "Could not create alert." : "Alarm oluşturulamadı.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="modal-card"
        role="dialog"
        aria-modal="true"
        aria-label={en ? `${pair} Price Alert` : `${pair} Fiyat Alarmı`}
      >
        <div className="modal-header">
          <h2>{en ? `${pair} Price Alert` : `${pair} Fiyat Alarmı`}</h2>
          <button
            type="button"
            className="modal-close-btn"
            onClick={onClose}
            aria-label={en ? "Close" : "Kapat"}
          >
            ×
          </button>
        </div>

        <p style={{ color: "#94a3b8", fontSize: 13.5, margin: "0 0 14px" }}>
          {en
            ? "Notify me when the price moves:"
            : "Fiyat şu koşula ulaşınca haber ver:"}
        </p>

        <div className="order-side-tabs">
          <button
            type="button"
            className={`order-side-btn ${direction === "ABOVE" ? "active-buy" : ""}`}
            onClick={() => setDirection("ABOVE")}
          >
            {en ? "Rises above" : "Üstüne çıkınca"}
          </button>
          <button
            type="button"
            className={`order-side-btn ${direction === "BELOW" ? "active-sell" : ""}`}
            onClick={() => setDirection("BELOW")}
          >
            {en ? "Drops below" : "Altına inince"}
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <label className="order-field-label">
            {en ? "Target price (USDT)" : "Hedef fiyat (USDT)"}
            <input
              type="text"
              inputMode="decimal"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              placeholder="100000.00"
              disabled={submitting}
            />
          </label>

          {error && (
            <p className="order-error" role="alert">
              {error}
            </p>
          )}

          <button
            type="submit"
            className="order-submit-btn submit-buy"
            disabled={submitting || !price.trim()}
          >
            {submitting
              ? en
                ? "Saving..."
                : "Kaydediliyor..."
              : en
                ? "Save Alert"
                : "Alarmı Kaydet"}
          </button>
        </form>
      </div>
    </div>
  );
};
