import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";

type FaqItem = {
  qTr: string;
  aTr: string;
  qEn: string;
  aEn: string;
};

const FAQ_ITEMS: FaqItem[] = [
  {
    qTr: "Gerçek para kullanıyor muyum? Herhangi bir finansal risk var mı?",
    aTr: "Hayır. Kayıt olduğunuzda hesabınıza otomatik olarak 10,000 USDT sanal başlangıç bakiyesi tanımlanır. Tüm alım-satım, para yatırma ve çekme işlemleri tamamen simülasyondur; gerçek para, gerçek varlık veya yatırım tavsiyesi içermez.",
    qEn: "Do I use real money? Is there any financial risk?",
    aEn: "No. When you register, your account automatically starts with a 10,000 USDT virtual balance. All trades, deposits, and withdrawals are strictly simulated with no real money, real assets, or investment advice.",
  },
  {
    qTr: "Fiyatlar nereden geliyor ve bağlantı koparsa ne olur?",
    aTr: "Canlı fiyatlar Binance'in herkese açık piyasa akışından saniyede bir aktarılır. Bağlantı kesilirse veya fiyat 5 saniyeden eski (bayat) hâle gelirse, yanlış fiyattan işlem yapmamanız için emir paneli otomatik olarak kilitlenir.",
    qEn: "Where do prices come from and what happens if the feed drops?",
    aEn: "Live prices stream every second from Binance's public market data feed. If the connection drops or a quote becomes older than 5 seconds (stale), the order panel automatically locks so you never trade on stale prices.",
  },
  {
    qTr: "Hangi emir türlerini ve özellikleri kullanabilirim?",
    aTr: "Piyasa (miktar veya USDT tutarı ile), Limit ve satış yönünde Stop-zarar emirleri verebilirsiniz. Ayrıca %25–%100 hızlı seçim butonları, hedef fiyata ulaşınca uyaran Fiyat Alarmları, Sanal Cüzdan ve canlı mum grafikleri sunulur.",
    qEn: "Which order types and features are available?",
    aEn: "You can place Market (by quantity or USDT amount), Limit, and sell-side Stop-loss orders. The platform also includes 25%–100% quick-fill buttons, server-side Price Alerts, a Virtual Wallet, and live candlestick charts.",
  },
  {
    qTr: "Komisyon ve alış-satış farkı (spread) nasıl hesaplanır?",
    aTr: "Gerçekçi bir simülasyon için alımlarda en iyi satış (ask), satımlarda en iyi alış (bid) fiyatı uygulanır ve her işlemden %0.1 komisyon kesilir. Tüm hesaplamalar kayan nokta hatası olmadan kesin ondalık hassasiyetle yapılır.",
    qEn: "How are trading fees and the bid-ask spread calculated?",
    aEn: "For a realistic simulation, buy orders fill at the best ask price, sell orders fill at the best bid price, and each trade applies a 0.1% exchange fee. All calculations use exact decimal arithmetic without floating-point rounding drift.",
  },
  {
    qTr: "Başlamak için kimlik doğrulama veya borsa API anahtarı gerekiyor mu?",
    aTr: "Hayır. Yalnızca bir e-posta adresi ve en az 8 karakterli (en az 1 harf ve 1 rakam içeren) bir parola ile saniyeler içinde başlayabilirsiniz; kimlik doğrulama (KYC), kart bilgisi veya harici borsa hesabı gerekmez.",
    qEn: "Do I need KYC verification or an exchange API key to start?",
    aEn: "No. You can sign up in seconds with just an email address and an 8+ character password (including at least 1 letter and 1 number) — no KYC verification, payment card, or external exchange API key is required.",
  },
];

export default function Landing() {
  const { user, loading } = useAuth();
  const { lang } = useLanguage();
  const en = lang === "en";
  const [openFaq, setOpenFaq] = useState<number | null>(null);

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
    <>
    <section className="landing-page">
      <div className="landing-floating-coins" aria-hidden="true">
        <svg className="landing-orbit-svg" viewBox="0 0 1440 720" preserveAspectRatio="none">
          <path
            d="M -40 480 Q 340 270 720 390 T 1480 280"
            fill="none"
            stroke="rgba(240, 135, 38, 0.14)"
            strokeWidth="1.2"
          />
          <path
            d="M -40 170 Q 420 290 880 150 T 1480 220"
            fill="none"
            stroke="rgba(217, 59, 22, 0.1)"
            strokeWidth="1"
          />
        </svg>

        <span className="landing-spark landing-spark-1" />
        <span className="landing-spark landing-spark-2" />
        <span className="landing-spark landing-spark-3" />
        <span className="landing-spark landing-spark-4" />
        <span className="landing-spark landing-spark-5" />

        {/* BTC */}
        <svg className="landing-coin landing-coin-btc" viewBox="0 0 64 64" fill="none">
          <path
            d="M44.2 27.6c.6-4.1-2.5-6.3-6.8-7.8l1.4-5.6-3.4-.8-1.4 5.4c-.9-.2-1.8-.4-2.7-.6l1.4-5.5-3.4-.8-1.4 5.6c-.7-.2-1.5-.3-2.2-.5l-4.7-1.2-.9 3.6s2.5.6 2.5.6c1.4.3 1.6 1.3 1.6 2l-1.6 6.4c.1 0 .2.1.3.1l-.3-.1-2.2 9c-.2.4-.6 1-1.6.8 0 0-2.5-.6-2.5-.6l-1.7 3.9 4.4 1.1c.8.2 1.6.4 2.4.6l-1.4 5.7 3.4.8 1.4-5.6c.9.3 1.8.5 2.7.7l-1.4 5.5 3.4.8 1.4-5.7c5.8 1.1 10.2.7 12-4.6 1.5-4.2-.1-6.7-3.1-8.3 2.2-.5 3.9-2 4.3-5.1zm-7.8 10.9c-1.1 4.2-8.2 1.9-10.5 1.4l1.9-7.5c2.3.6 9.7 1.7 8.6 6.1zm1-11c-1 3.8-6.9 1.9-8.8 1.4l1.7-6.8c1.9.5 8.1 1.4 7.1 5.4z"
            fill="currentColor"
          />
        </svg>

        {/* XRP */}
        <svg className="landing-coin landing-coin-xrp" viewBox="0 0 64 64" fill="none">
          <path
            d="M14 14h7.2l10.8 10.9L42.8 14H50L35.6 28.5a5.1 5.1 0 0 1-7.2 0L14 14zm36 36h-7.2L32 39.1 21.2 50H14l14.4-14.5a5.1 5.1 0 0 1 7.2 0L50 50z"
            fill="currentColor"
          />
        </svg>

        {/* SOL */}
        <svg className="landing-coin landing-coin-sol" viewBox="0 0 64 64" fill="none">
          <path
            d="M16.5 41.5a2 2 0 0 1 1.4-.6h33.2c.9 0 1.3 1.1.7 1.7l-6.6 6.6a2 2 0 0 1-1.4.6H10.6c-.9 0-1.3-1.1-.7-1.7l6.6-6.6zm0-26a2 2 0 0 1 1.4-.6h33.2c.9 0 1.3 1.1.7 1.7l-6.6 6.6a2 2 0 0 1-1.4.6H10.6c-.9 0-1.3-1.1-.7-1.7l6.6-6.6zm28.7 13a2 2 0 0 0-1.4-.6H10.6c-.9 0-1.3 1.1-.7 1.7l6.6 6.6a2 2 0 0 0 1.4.6h33.2c.9 0 1.3-1.1.7-1.7l-6.6-6.6z"
            fill="currentColor"
          />
        </svg>

        {/* ETH */}
        <svg className="landing-coin landing-coin-eth" viewBox="0 0 64 64" fill="none">
          <path d="M32 6L16 32.5 32 42l16-9.5L32 6z" fill="currentColor" fillOpacity="0.92" />
          <path d="M32 6v36l16-9.5L32 6z" fill="currentColor" fillOpacity="0.65" />
          <path d="M32 45.2L16 35.7 32 58l16-22.3-16 9.5z" fill="currentColor" fillOpacity="0.88" />
        </svg>

        {/* BNB */}
        <svg className="landing-coin landing-coin-bnb" viewBox="0 0 64 64" fill="none">
          <path
            d="M32 10l9.6 9.6-5.5 5.5L32 21l-4.1 4.1-5.5-5.5L32 10zm-16.5 16.5L21 32l-5.5 5.5L10 32l5.5-5.5zm33 0L54 32l-5.5 5.5L43 32l5.5-5.5zM32 26.5L37.5 32 32 37.5 26.5 32 32 26.5zm0 27.5l-9.6-9.6 5.5-5.5L32 43l4.1-4.1 5.5 5.5L32 54z"
            fill="currentColor"
          />
        </svg>

        {/* USDT */}
        <svg className="landing-coin landing-coin-usdt" viewBox="0 0 64 64" fill="none">
          <circle cx="32" cy="32" r="24" stroke="currentColor" strokeWidth="2.5" strokeOpacity="0.55" />
          <path
            d="M20 21h24v5.2h-9.2v4.6c5.8.3 10.2 1.6 10.2 3.2s-4.4 2.9-10.2 3.2V47h-5.6v-9.8c-5.8-.3-10.2-1.6-10.2-3.2s4.4-2.9 10.2-3.2v-4.6H20V21zm12 13.7c5.2 0 9.4-.8 9.4-1.7s-4.2-1.7-9.4-1.7-9.4.8-9.4 1.7 4.2 1.7 9.4 1.7z"
            fill="currentColor"
          />
        </svg>
      </div>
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
              <span className="landing-stat-value">{en ? "12 Pairs" : "12 Parite"}</span>
              <span className="landing-stat-label">
                {en ? "BTC, ETH, BNB, SOL, XRP and more · Live Feed" : "BTC, ETH, BNB, SOL, XRP ve daha fazlası · Canlı Akış"}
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

    <section className="landing-faq-section" aria-labelledby="landing-faq-heading">
      <div className="landing-faq">
        <h2 id="landing-faq-heading" className="landing-faq-title">
          {en ? "Frequently Asked Questions" : "Sıkça Sorulan Sorular"}
        </h2>
        <div className="landing-faq-list">
          {FAQ_ITEMS.map((item, idx) => {
            const isOpen = openFaq === idx;
            const triggerId = `landing-faq-trigger-${idx}`;
            const panelId = `landing-faq-panel-${idx}`;
            return (
              <div key={idx} className={`landing-faq-item ${isOpen ? "is-open" : ""}`}>
                <button
                  id={triggerId}
                  type="button"
                  className="landing-faq-trigger"
                  aria-expanded={isOpen}
                  aria-controls={panelId}
                  onClick={() => setOpenFaq(isOpen ? null : idx)}
                >
                  <span className="landing-faq-num">{idx + 1}</span>
                  <span className="landing-faq-question">{en ? item.qEn : item.qTr}</span>
                  <span className="landing-faq-icon" aria-hidden="true">
                    {isOpen ? "−" : "+"}
                  </span>
                </button>
                {isOpen && (
                  <div
                    id={panelId}
                    role="region"
                    aria-labelledby={triggerId}
                    className="landing-faq-answer"
                  >
                    {en ? item.aEn : item.aTr}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </section>
    </>
  );
}
