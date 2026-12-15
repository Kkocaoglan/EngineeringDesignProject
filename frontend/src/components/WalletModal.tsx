import { useRef, useState, type FC } from "react";
import { ApiError, api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
import { calcReservedCash, formatMoney, validateTransferAmount } from "../utils/format";

type WalletModalProps = {
  onClose: () => void;
};

export const WalletModal: FC<WalletModalProps> = ({ onClose }) => {
  const { user, refreshMe } = useAuth();
  const { lang } = useLanguage();
  const en = lang === "en";

  const [tab, setTab] = useState<"DEPOSIT" | "WITHDRAW">("DEPOSIT");
  const [amount, setAmount] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const keyRef = useRef(crypto.randomUUID());

  if (!user) return null;

  const availableCash = user.available_cash ?? user.cash ?? "0";
  const reserved = calcReservedCash(user.cash, user.available_cash);

  const switchTab = (next: "DEPOSIT" | "WITHDRAW") => {
    setTab(next);
    setError("");
    setSuccess("");
    keyRef.current = crypto.randomUUID();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSuccess("");

    // Yatırmada istemci doğrulaması; çekmede backend 422 INSUFFICIENT_FUNDS akışını test etmek için
    // format kontrolü yapılır, bakiye aşımı da gösterilir ama backend'e de güvenli şekilde gidebilir.
    const check = validateTransferAmount(amount, tab, null);
    if (!check.valid) {
      setError(check.error);
      return;
    }

    setSubmitting(true);
    setRetrying(false);
    try {
      const res =
        tab === "DEPOSIT"
          ? await api.deposit(check.normalized, keyRef.current, () => setRetrying(true))
          : await api.withdraw(check.normalized, keyRef.current, () => setRetrying(true));

      keyRef.current = crypto.randomUUID();
      setAmount("");
      await refreshMe();
      setSuccess(
        tab === "DEPOSIT"
          ? en
            ? `Deposited ${formatMoney(res.amount)} USDT. Balance: ${formatMoney(res.cash_after)} USDT`
            : `${formatMoney(res.amount)} USDT yatırıldı. Yeni bakiye: ${formatMoney(res.cash_after)} USDT`
          : en
            ? `Withdrew ${formatMoney(res.amount)} USDT. Balance: ${formatMoney(res.cash_after)} USDT`
            : `${formatMoney(res.amount)} USDT çekildi. Yeni bakiye: ${formatMoney(res.cash_after)} USDT`
      );
    } catch (err) {
      if (err instanceof ApiError) {
        // Kesin sonuç (4xx) geldiyse yeni işlem için yeni anahtar; belirsizse aynı anahtar kalır
        if (err.code !== "UNKNOWN_OUTCOME") {
          keyRef.current = crypto.randomUUID();
        }
        setError(err.message);
      } else {
        setError(en ? "Transfer failed." : "İşlem tamamlanamadı.");
      }
    } finally {
      setRetrying(false);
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
        aria-label={en ? "Wallet" : "Cüzdan"}
      >
        <div className="modal-header">
          <h2>{en ? "Virtual Wallet" : "Sanal Cüzdan"}</h2>
          <button
            type="button"
            className="modal-close-btn"
            onClick={onClose}
            aria-label={en ? "Close" : "Kapat"}
          >
            ×
          </button>
        </div>

        <div className="modal-sim-banner">
          {en ? "Simulation — not real money." : "Simülasyon — gerçek para değildir."}
        </div>

        <div className="order-meta" style={{ marginBottom: 14 }}>
          <p>
            <span>{en ? "Available balance" : "Kullanılabilir bakiye"}</span>
            <strong>{formatMoney(availableCash)} USDT</strong>
          </p>
          {reserved && (
            <p style={{ color: "#fbbf24", fontSize: 12.5 }}>
              <span>
                {en
                  ? `${formatMoney(reserved.toFixed(2))} USDT reserved in open orders`
                  : `${formatMoney(reserved.toFixed(2))} USDT emirlerde ayrılmış`}
              </span>
            </p>
          )}
        </div>

        <div className="order-side-tabs">
          <button
            type="button"
            className={`order-side-btn ${tab === "DEPOSIT" ? "active-buy" : ""}`}
            onClick={() => switchTab("DEPOSIT")}
          >
            {en ? "Deposit" : "Yatır"}
          </button>
          <button
            type="button"
            className={`order-side-btn ${tab === "WITHDRAW" ? "active-sell" : ""}`}
            onClick={() => switchTab("WITHDRAW")}
          >
            {en ? "Withdraw" : "Çek"}
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <label className="order-field-label">
            {en ? "Amount (USDT)" : "Tutar (USDT)"}
            <input
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder="500.00"
              disabled={submitting}
            />
          </label>

          {error && (
            <p className="order-error" role="alert">
              {error}
            </p>
          )}
          {success && <p className="order-success">{success}</p>}

          <button
            type="submit"
            className={`order-submit-btn ${tab === "DEPOSIT" ? "submit-buy" : "submit-sell"}`}
            disabled={submitting || !amount.trim()}
          >
            {retrying
              ? en
                ? "Checking outcome..."
                : "Sonuç kontrol ediliyor..."
              : submitting
                ? en
                  ? "Processing..."
                  : "İşleniyor..."
                : tab === "DEPOSIT"
                  ? en
                    ? "Confirm Deposit"
                    : "Yatırmayı Onayla"
                  : en
                    ? "Confirm Withdrawal"
                    : "Çekmeyi Onayla"}
          </button>
        </form>
      </div>
    </div>
  );
};
