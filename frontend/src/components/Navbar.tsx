import { useState, type FC } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
import { useMarketSource } from "../hooks/useLiveStream";
import { calcReservedCash, formatMoney } from "../utils/format";
import { WalletModal } from "./WalletModal";
import Decimal from "decimal.js";

function formatCash(val?: string) {
  if (!val) return "—";
  try {
    return new Decimal(val).toFixed(2);
  } catch {
    return val;
  }
}

export const Navbar: FC = () => {
  const { user, logout } = useAuth();
  const { lang, setLang } = useLanguage();
  const marketSource = useMarketSource();
  const navigate = useNavigate();
  const location = useLocation();
  const en = lang === "en";
  const [walletOpen, setWalletOpen] = useState(false);

  const displayCash = user?.available_cash ?? user?.cash;
  const reservedCash = calcReservedCash(user?.cash, user?.available_cash);

  const handleLogout = async () => {
    await logout();
    navigate("/");
  };

  const navLinkStyle = (path: string) => {
    const active = location.pathname === path;
    return {
      color: active ? "#38bdf8" : "#cbd5e1",
      background: active ? "rgba(56, 189, 248, 0.12)" : "transparent",
      border: active ? "1px solid rgba(56, 189, 248, 0.25)" : "1px solid transparent",
      textDecoration: "none",
      fontWeight: active ? 600 : 500,
      fontSize: "15px",
      padding: "7px 16px",
      borderRadius: "8px",
      transition: "all 0.15s ease",
      letterSpacing: "-0.01em",
    } as const;
  };

  return (
    <header style={{ background: "#111827", borderBottom: "1px solid #1e293b" }}>
      {/* REPLAY / SİMÜLASYON modu sabit turuncu uyarı bandı (Rehber 2.10 & 2.15) */}
      {marketSource !== null && marketSource !== "live" && (
        <div
          role="status"
          data-testid="replay-banner"
          style={{
            background: "#ea580c",
            color: "#ffffff",
            padding: "8px 12px",
            textAlign: "center",
            fontSize: "13px",
            fontWeight: 600,
            borderBottom: "1px solid #c2410c",
          }}
        >
          {marketSource === "replay"
            ? en
              ? "REPLAY — recorded data, not live."
              : "REPLAY — kayıtlı veri, canlı değil."
            : en
              ? "SIMULATION — random prices, not live."
              : "SİMÜLASYON — rastgele fiyat, canlı değil."}
        </div>
      )}

      {/* Sabit uyarı bandı (Rehber Şartı) */}
      <div
        style={{
          background: "#080d18",
          color: "#94a3b8",
          padding: "7px 14px",
          textAlign: "center",
          fontSize: "12.5px",
          borderBottom: "1px solid #1e293b",
          letterSpacing: "0.01em",
        }}
      >
        {en
          ? "Virtual balance — No real money or assets — Not investment advice. Data source: Binance."
          : "Sanal bakiye — Gerçek para ve varlık yoktur — Yatırım tavsiyesi değildir. Veri kaynağı: Binance."}
      </div>

      <nav className="navbar-inner">
        <div className="navbar-group">
          <Link
            to={user ? "/market" : "/"}
            style={{
              textDecoration: "none",
              color: "#f8fafc",
              fontWeight: 700,
              fontSize: "18px",
              display: "flex",
              alignItems: "center",
              gap: "10px",
              letterSpacing: "-0.02em",
            }}
          >
            <img
              src="/logo.png"
              alt=""
              width={34}
              height={34}
              style={{
                borderRadius: "8px",
                objectFit: "cover",
                display: "block",
                flexShrink: 0,
              }}
            />
            {en ? "Virtual Portfolio" : "Sanal Portföy"}
          </Link>

          {user && (
            <div className="navbar-links">
              <Link to="/market" style={navLinkStyle("/market")}>
                {en ? "Markets" : "Piyasa"}
              </Link>
              <Link to="/portfolio" style={navLinkStyle("/portfolio")}>
                {en ? "Portfolio" : "Portföy"}
              </Link>
              <Link to="/history" style={navLinkStyle("/history")}>
                {en ? "History" : "Geçmiş"}
              </Link>
            </div>
          )}
        </div>

        <div className="navbar-actions">
          {/* Dil Seçici (TR | EN) */}
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              background: "#0f172a",
              border: "1px solid #24324a",
              borderRadius: "999px",
              padding: "2px",
            }}
          >
            <button
              type="button"
              onClick={() => setLang("tr")}
              style={{
                border: "none",
                background: !en ? "#1e293b" : "transparent",
                color: !en ? "#38bdf8" : "#64748b",
                fontWeight: 700,
                fontSize: "12px",
                padding: "4px 10px",
                borderRadius: "999px",
                cursor: "pointer",
              }}
            >
              TR
            </button>
            <button
              type="button"
              onClick={() => setLang("en")}
              style={{
                border: "none",
                background: en ? "#1e293b" : "transparent",
                color: en ? "#38bdf8" : "#64748b",
                fontWeight: 700,
                fontSize: "12px",
                padding: "4px 10px",
                borderRadius: "999px",
                cursor: "pointer",
              }}
            >
              EN
            </button>
          </div>

          {user ? (
            <>
              <div className="navbar-user-pill">
                <span className="navbar-user-email" title={user.email}>
                  {user.email}
                </span>
                <span style={{ color: "#334155" }}>|</span>
                <strong style={{ color: "#38bdf8", fontVariantNumeric: "tabular-nums" }}>
                  {formatCash(displayCash)} USDT
                </strong>
                {reservedCash && (
                  <span
                    className="navbar-reserved-note"
                    title={
                      en
                        ? `${formatMoney(reservedCash.toFixed(2))} USDT reserved in open orders`
                        : `${formatMoney(reservedCash.toFixed(2))} USDT emirlerde ayrılmış`
                    }
                  >
                    {en
                      ? `(${formatMoney(reservedCash.toFixed(2))} USDT reserved)`
                      : `(${formatMoney(reservedCash.toFixed(2))} USDT emirlerde ayrılmış)`}
                  </span>
                )}
              </div>
              <button
                type="button"
                className="navbar-wallet-btn"
                onClick={() => setWalletOpen(true)}
              >
                {en ? "Wallet" : "Cüzdan"}
              </button>
              <button
                onClick={handleLogout}
                style={{
                  background: "#1e293b",
                  color: "#e2e8f0",
                  border: "1px solid #334155",
                  padding: "7px 14px",
                  borderRadius: "8px",
                  cursor: "pointer",
                  fontSize: "13.5px",
                  fontWeight: 500,
                }}
              >
                {en ? "Log Out" : "Çıkış Yap"}
              </button>
              {walletOpen && <WalletModal onClose={() => setWalletOpen(false)} />}
            </>
          ) : (
            <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
              <Link
                to="/login"
                style={{
                  color: "#f8fafc",
                  background: "transparent",
                  border: "1px solid #475569",
                  textDecoration: "none",
                  padding: "8px 20px",
                  borderRadius: "999px",
                  fontSize: "14px",
                  fontWeight: 600,
                  letterSpacing: "-0.01em",
                }}
              >
                {en ? "Log In" : "Giriş Yap"}
              </Link>
              <Link
                to="/register"
                style={{
                  background: "linear-gradient(135deg, #00c6ff 0%, #0072ff 100%)",
                  color: "#ffffff",
                  textDecoration: "none",
                  padding: "8px 22px",
                  borderRadius: "999px",
                  fontWeight: 700,
                  fontSize: "14px",
                  letterSpacing: "-0.01em",
                  boxShadow: "0 4px 14px rgba(0, 140, 255, 0.35)",
                }}
              >
                {en ? "Sign Up" : "Kayıt Ol"}
              </Link>
            </div>
          )}
        </div>
      </nav>
    </header>
  );
};
