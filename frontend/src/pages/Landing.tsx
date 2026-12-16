import { Link, Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";

export default function Landing() {
  const { user, loading } = useAuth();
  const { lang } = useLanguage();
  const en = lang === "en";

  if (loading) {
    return (
      <div className="loading-screen">
        {en ? "Loading..." : "Yükleniyor..."}
      </div>
    );
  }

  if (user) {
    return <Navigate to="/market" replace />;
  }

  return (
    <section className="landing-page">
      <div className="landing-ember-arc" aria-hidden="true">
        <svg viewBox="0 0 1440 520" preserveAspectRatio="none">
          <defs>
            <radialGradient id="emberCorona" cx="50%" cy="88%" r="65%">
              <stop offset="0%" stopColor="#050505" stopOpacity="0.96" />
              <stop offset="58%" stopColor="#6d0b09" stopOpacity="0.48" />
              <stop offset="76%" stopColor="#d93b16" stopOpacity="0.42" />
              <stop offset="88%" stopColor="#f08726" stopOpacity="0.24" />
              <stop offset="100%" stopColor="#050505" stopOpacity="0" />
            </radialGradient>
            <linearGradient id="emberRim" x1="0%" y1="50%" x2="100%" y2="50%">
              <stop offset="0%" stopColor="#6d0b09" stopOpacity="0" />
              <stop offset="18%" stopColor="#d93b16" stopOpacity="0.7" />
              <stop offset="50%" stopColor="#ffd28e" stopOpacity="1" />
              <stop offset="82%" stopColor="#d93b16" stopOpacity="0.7" />
              <stop offset="100%" stopColor="#6d0b09" stopOpacity="0" />
            </linearGradient>
            <filter id="emberBlur" x="-15%" y="-35%" width="130%" height="170%">
              <feGaussianBlur stdDeviation="14" />
            </filter>
            <filter id="emberTight" x="-10%" y="-25%" width="120%" height="150%">
              <feGaussianBlur stdDeviation="3.5" />
            </filter>
          </defs>
          <path
            d="M 40 500 Q 720 -120 1400 500 Z"
            fill="url(#emberCorona)"
          />
          <path
            d="M 40 490 Q 720 -120 1400 490"
            fill="none"
            stroke="url(#emberRim)"
            strokeWidth="26"
            filter="url(#emberBlur)"
            opacity="0.85"
          />
          <path
            d="M 40 490 Q 720 -120 1400 490"
            fill="none"
            stroke="url(#emberRim)"
            strokeWidth="6"
            filter="url(#emberTight)"
            opacity="0.95"
          />
          <path
            d="M 40 490 Q 720 -120 1400 490"
            fill="none"
            stroke="#fff1d6"
            strokeWidth="1.6"
            opacity="0.9"
          />
        </svg>
      </div>
      <div className="landing-hero">
        <div className="landing-badge">
          <span className="landing-badge-dot" />
          {en
            ? "LIVE MARKET SIMULATOR · BINANCE DATA STREAM"
            : "CANLI PİYASA SİMÜLATÖRÜ · BİNANCE VERİ AKIŞI"}
        </div>

        {en ? (
          <h1 className="landing-title">
            Build your strategy first,<br />
            explore the market <span>risk-free.</span>
          </h1>
        ) : (
          <h1 className="landing-title">
            Önce stratejini kur,<br />
            <span>risksiz işlemle</span> piyasayı keşfet.
          </h1>
        )}

        {en ? (
          <p className="landing-subtitle">
            Trade with <strong>10,000 USDT</strong> virtual balance using real-time crypto
            exchange prices. Manage your portfolio, analyze candlestick charts, and track your
            trade history without risking real capital.
          </p>
        ) : (
          <p className="landing-subtitle">
            Gerçek zamanlı kripto borsa fiyatlarıyla <strong>10,000 USDT</strong> sanal bakiye
            üzerinden alım-satım yapın. Gerçek para riske atmadan portföyünüzü yönetin,
            mum grafiklerini inceleyin ve işlem geçmişinizi takip edin.
          </p>
        )}

        <div className="landing-actions">
          <Link to="/register" className="landing-btn-primary">
            {en ? "Get Started" : "Hemen Başla"}
          </Link>
        </div>

        <div className="landing-showcase-frame">
          <div className="landing-showcase-bar" aria-hidden="true">
            <div className="landing-showcase-dots">
              <span />
              <span />
              <span />
            </div>
            <span className="landing-showcase-pill">
              {en ? "LIVE SANDBOX · BINANCE FEED" : "CANLI SİMÜLASYON · BİNANCE AKIŞI"}
            </span>
          </div>

          <div className="landing-stats">
            <div className="landing-stat-item landing-stat-featured">
              <span className="landing-stat-value">10,000 USDT</span>
              <span className="landing-stat-label">
                {en ? "Starting Virtual Balance" : "Başlangıç Sanal Bakiye"}
              </span>
            </div>
            <div className="landing-stat-item">
              <span className="landing-stat-value">{en ? "5 Pairs" : "5 Parite"}</span>
              <span className="landing-stat-label">
                {en ? "BTC, ETH, BNB, SOL, XRP Live Feed" : "BTC, ETH, BNB, SOL, XRP Canlı Akış"}
              </span>
            </div>
            <div className="landing-stat-item">
              <span className="landing-stat-value">%0.1</span>
              <span className="landing-stat-label">
                {en ? "Realistic Exchange Fee & Spread" : "Gerçekçi Borsa Komisyonu & Spread"}
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
