import { useState, type FC } from "react";
import { ApiError, api, type PriceAlert } from "../api/client";
import { useLanguage } from "../context/languageContextDef";
import { formatMoney, isImmediateAlertTrigger, validatePriceInput } from "../utils/format";
import { digitsOf } from "../utils/orderPreview";
import { formatPair } from "../utils/symbols";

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
  const [price, setPrice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const pair = formatPair(symbol);
  const priceDigits = digitsOf(symbol);
  const livePriceText = currentBid ? `${formatMoney(currentBid, priceDigits)} USDT` : "—";
  const immediateWarning = isImmediateAlertTrigger(direction, price, currentBid);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setError("");

    const check = validatePriceInput(price);
    if (!check.valid) {
      setError(check.error);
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
        price: check.normalized,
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

        <p className="modal-subtitle">
          {en
            ? "Notify me when the price moves:"
            : "Fiyat şu koşula ulaşınca haber ver:"}
        </p>

        <div className="alert-live-price-bar" data-testid="alert-live-price">
          <span>{en ? "Current price (bid)" : "Güncel fiyat (bid)"}</span>
          <strong>{livePriceText}</strong>
        </div>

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
              placeholder={currentBid ? formatMoney(currentBid, priceDigits) : "100000.00"}
              disabled={submitting}
            />
          </label>

          {immediateWarning && (
            <p className="order-warning" role="status" data-testid="alert-immediate-warning">
              {en
                ? "Warning: This target will trigger immediately at the current price (enter above current price for Rises above, or below for Drops below)."
                : "Uyarı: Bu hedef mevcut fiyatla hemen tetiklenecektir (Üstüne çıkınca için güncel fiyattan yüksek, Altına inince için düşük bir hedef girin)."}
            </p>
          )}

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
