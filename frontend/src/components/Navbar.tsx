import { useState, type FC } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
import { useMarketSource } from "../hooks/useLiveStream";
import { calcReservedCash, formatMoney, formatUserDisplayName } from "../utils/format";
import { WalletModal } from "./WalletModal";

function formatCash(val?: string) {
  if (!val) return "—";
  return formatMoney(val, 2);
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

  const navLinkClass = (path: string) =>
    `navbar-link${location.pathname === path ? " active" : ""}`;

  return (
    <header className="site-header">
      {/* REPLAY / SİMÜLASYON modu sabit turuncu uyarı bandı (Rehber 2.10 & 2.15) */}
      {marketSource !== null && marketSource !== "live" && (
        <div
          role="status"
          data-testid="replay-banner"
          className="site-replay-banner"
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
      <div className="site-disclaimer">
        {en
          ? "Virtual balance — No real money or assets — Not investment advice. Data source: Binance."
          : "Sanal bakiye — Gerçek para ve varlık yoktur — Yatırım tavsiyesi değildir. Veri kaynağı: Binance."}
      </div>

      <nav className="navbar-inner">
        <div className="navbar-group">
          <Link
            to={user ? "/market" : "/"}
            className="navbar-brand"
          >
            <img
              src="/logo.png"
              alt=""
              width={54}
              height={34}
              className="navbar-brand-logo"
            />
            {en ? "Virtual Portfolio" : "Sanal Portföy"}
          </Link>

          {user && (
            <div className="navbar-links">
              <Link to="/market" className={navLinkClass("/market")}>
                {en ? "Markets" : "Piyasa"}
              </Link>
              <Link to="/portfolio" className={navLinkClass("/portfolio")}>
                {en ? "Portfolio" : "Portföy"}
              </Link>
              <Link to="/history" className={navLinkClass("/history")}>
                {en ? "History" : "Geçmiş"}
              </Link>
            </div>
          )}
        </div>

        <div className="navbar-actions">
          {/* Dil Seçici (TR | EN) */}
          <div className="navbar-lang-switch">
            <button
              type="button"
              onClick={() => setLang("tr")}
              className={`navbar-lang-btn${!en ? " active" : ""}`}
            >
              TR
            </button>
            <button
              type="button"
              onClick={() => setLang("en")}
              className={`navbar-lang-btn${en ? " active" : ""}`}
            >
              EN
            </button>
          </div>

          {user ? (
            <>
              <div className="navbar-user-pill">
                <span
                  className="navbar-user-email"
                  data-testid="navbar-user-display"
                  title={formatUserDisplayName(user)}
                >
                  {formatUserDisplayName(user)}
                </span>
                <span className="navbar-divider">|</span>
                <strong className="navbar-cash">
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
                      ? `(${formatMoney(reservedCash.toFixed(2))} reserved)`
                      : `(${formatMoney(reservedCash.toFixed(2))} ayrılmış)`}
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
                className="navbar-logout-btn"
              >
                {en ? "Log Out" : "Çıkış Yap"}
              </button>
              {walletOpen && <WalletModal onClose={() => setWalletOpen(false)} />}
            </>
          ) : (
            <div className="navbar-auth-actions">
              <Link
                to="/login"
                className="navbar-login-btn"
              >
                {en ? "Log In" : "Giriş Yap"}
              </Link>
              <Link
                to="/register"
                className="navbar-signup-btn"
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
