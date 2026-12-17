import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import Decimal from "decimal.js";
import { createChart, ColorType } from "lightweight-charts";
import { CoinIcon } from "../components/CoinIcon";
import { useLanguage } from "../context/languageContextDef";
import { usePortfolioStream } from "../hooks/useLiveStream";
import {
  calcPositionRoiPct,
  formatMoney as money,
  formatQty as qty,
  isDustPosition,
  signClass,
} from "../utils/format";
import { candlePriceFormat, digitsOf } from "../utils/orderPreview";
import { formatPair, getBaseAsset } from "../utils/symbols";

/* ---------- Ayarlar ---------- */
const API_BASE = "/api";

type MarketSymbol = { symbol: string; step_size?: string | null };

const COLORS = [
  "#F08726",
  "#D93B16",
  "#6D0B09",
  "#FF9F43",
  "#EFEFEF",
  "#B84417",
  "#8C1911",
  "#E06E2B",
  "#C78A5B",
  "#7A3B27",
  "#541410",
  "#8E8784",
  "#474240",
];

type PortfolioErrorCode = "NETWORK" | "NOT_AUTHENTICATED" | "GENERIC";

function formatPortfolioError(code: string, fallback: "PORTFOLIO" | "HISTORY" | "CANDLES", en: boolean): string {
  if (!code) return "";
  if (code === "NETWORK") {
    return en ? "Could not reach the server." : "Sunucuya ulaşılamadı.";
  }
  if (code === "NOT_AUTHENTICATED") {
    return en ? "Your session has expired. Please log in again." : "Oturumun kapanmış. Lütfen tekrar giriş yap.";
  }
  if (fallback === "HISTORY") {
    return en ? "Failed to load equity history." : "Değer geçmişi alınamadı.";
  }
  if (fallback === "CANDLES") {
    return en ? "Failed to load candlestick data." : "Mum verisi alınamadı.";
  }
  return en ? "Failed to load portfolio data." : "Portföy verisi alınamadı.";
}

/* ---------- Tipler (docs/api.md) ---------- */
type Position = {
  symbol: string;
  quantity: string;
  avg_cost: string;
  market_value: string;
  unrealized_pnl: string;
};
type PortfolioData = {
  cash: string;
  equity: string;
  realized_pnl: string;
  unrealized_pnl: string;
  net_deposits?: string;
  valued_at: string;
  positions: Position[];
};
type EquityPoint = { taken_at: string; equity: string };
type Candle = { open_time: string; open: string; high: string; low: string; close: string };
type HistoryRange = "1h" | "1d" | "7d" | "30d";

const HISTORY_RANGES: Array<{ value: HistoryRange; labelTr: string; labelEn: string; titleTr: string; titleEn: string }> = [
  { value: "1h", labelTr: "1s", labelEn: "1h", titleTr: "son 1 saat", titleEn: "last 1 hour" },
  { value: "1d", labelTr: "1g", labelEn: "1d", titleTr: "son 1 gün", titleEn: "last 1 day" },
  { value: "7d", labelTr: "7g", labelEn: "7d", titleTr: "son 7 gün", titleEn: "last 7 days" },
  { value: "30d", labelTr: "30g", labelEn: "30d", titleTr: "son 30 gün", titleEn: "last 30 days" },
];
const CANDLE_REFRESH_MS = 15_000;

/* ---------- API ---------- */
class ApiError extends Error {
  code: PortfolioErrorCode;
  constructor(code: PortfolioErrorCode) {
    super(code);
    this.code = code;
  }
}

function extractCode(data: unknown): string {
  const obj = data as Record<string, any> | null;
  const c =
    obj?.code ??
    obj?.error?.code ??
    obj?.detail?.code ??
    (typeof obj?.detail === "string" ? obj.detail : undefined) ??
    (typeof obj?.error === "string" ? obj.error : undefined);
  return typeof c === "string" ? c : "UNKNOWN";
}

async function apiGet<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { credentials: "include" });
  } catch {
    throw new ApiError("NETWORK");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const code = extractCode(data);
    throw new ApiError(code === "NOT_AUTHENTICATED" || res.status === 401 ? "NOT_AUTHENTICATED" : "GENERIC");
  }
  return data as T;
}

/* ---------- Biçimlendirme ve pozisyon yardımcıları ---------- */
function hasQuantity(p: Position) {
  try {
    return new Decimal(p.quantity).gt(0);
  } catch {
    return false;
  }
}

/* ---------- Zaman (Türkiye saati) ---------- */
const trFormat = (opts: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("tr-TR", { timeZone: "Europe/Istanbul", ...opts });
const fmtTick = trFormat({ hour: "2-digit", minute: "2-digit" });
const fmtFull = trFormat({
  day: "2-digit", month: "2-digit", year: "numeric",
  hour: "2-digit", minute: "2-digit", second: "2-digit",
});

function toDate(iso: string) {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  return new Date(hasZone ? iso : iso + "Z");
}
function toSeconds(iso: string) {
  return Math.floor(toDate(iso).getTime() / 1000);
}

/* ---------- Sayfa ---------- */
export default function Portfolio() {
  const { lang } = useLanguage();
  const en = lang === "en";
  const [pf, setPf] = useState<PortfolioData | null>(null);
  const [pfError, setPfError] = useState("");
  const [history, setHistory] = useState<EquityPoint[]>([]);
  const [historyRange, setHistoryRange] = useState<HistoryRange>("1d");
  const [histError, setHistError] = useState("");
  const [symbols, setSymbols] = useState<string[]>([]);
  const [stepSizes, setStepSizes] = useState<Record<string, string>>({});
  const [symbol, setSymbol] = useState("");
  const [candleError, setCandleError] = useState("");
  const chartRef = useRef<HTMLDivElement>(null);
  const equityChartRef = useRef<HTMLDivElement>(null);

  // Sembol listesini /api/markets'ten al
  useEffect(() => {
    let alive = true;
    apiGet<MarketSymbol[]>("/markets")
      .then((rows) => {
        if (alive && Array.isArray(rows) && rows.length > 0) {
          const nextSymbols = rows.map((r) => r.symbol);
          setSymbols(nextSymbols);
          setSymbol((prev) => (prev && nextSymbols.includes(prev) ? prev : nextSymbols[0]));
          const steps: Record<string, string> = {};
          for (const r of rows) {
            if (r.step_size) steps[r.symbol] = r.step_size;
          }
          setStepSizes(steps);
        }
      })
      .catch(() => {
        /* /markets alınamazsa seçici boş kalır */
      });
    return () => {
      alive = false;
    };
  }, []);

  // Portföy: açılışta ve 5 sn'de bir yenilenir; SSE güncellemeleri paylaşılan akıştan gelir
  usePortfolioStream<PortfolioData>((data) => {
    setPf(data);
    setPfError("");
  });

  useEffect(() => {
    let alive = true;
    async function load() {
      try {
        const data = await apiGet<PortfolioData>("/portfolio");
        if (!alive) return;
        setPf(data);
        setPfError("");
      } catch (e) {
        if (alive) setPfError(e instanceof ApiError ? e.code : "GENERIC");
      }
    }
    load();
    const timer = setInterval(load, 5000);

    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  // Portföy değeri geçmişi: aralık değişince ve 30 sn'de bir yenilenir (#186)
  useEffect(() => {
    let alive = true;
    async function load() {
      try {
        const data = await apiGet<EquityPoint[]>(`/portfolio/history?range=${historyRange}`);
        if (!alive) return;
        setHistory(data);
        setHistError("");
      } catch (e) {
        if (alive) setHistError(e instanceof ApiError ? e.code : "GENERIC");
      }
    }
    load();
    const timer = setInterval(load, 30000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [historyRange]);

  // Portföy değeri çizgi grafiği (lightweight-charts)
  useEffect(() => {
    const el = equityChartRef.current;
    if (!el || history.length === 0) return;

    const chart = createChart(el, {
      width: el.clientWidth,
      height: 260,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#989390" },
      grid: {
        vertLines: { color: "rgba(255, 255, 255, 0.055)" },
        horzLines: { color: "rgba(255, 255, 255, 0.055)" },
      },
      crosshair: {
        vertLine: { color: "rgba(240, 135, 38, 0.45)" },
        horzLine: { color: "rgba(240, 135, 38, 0.45)" },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (t: unknown) => fmtTick.format(new Date(Number(t) * 1000)),
      },
      localization: {
        timeFormatter: (t: unknown) => fmtFull.format(new Date(Number(t) * 1000)),
      },
    });

    const lineSeries = chart.addAreaSeries({
      lineColor: "#F08726",
      topColor: "rgba(240, 135, 38, 0.36)",
      bottomColor: "rgba(109, 11, 9, 0.02)",
      lineWidth: 2,
    });

    const byTime = new Map<number, { time: number; value: number }>();
    for (const h of history) {
      const time = toSeconds(h.taken_at);
      if (Number.isNaN(time)) continue;
      byTime.set(time, { time, value: Number(h.equity) });
    }
    const data = [...byTime.values()].sort((a, b) => a.time - b.time);
    lineSeries.setData(data as never);
    chart.timeScale().fitContent();

    const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }));
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
    };
  }, [history]);

  // Mum grafiği: coin değişince yeniden kurulur
  useEffect(() => {
    const el = chartRef.current;
    if (!el || !symbol) return;
    setCandleError("");

    const chart = createChart(el, {
      width: el.clientWidth,
      height: 320,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#989390" },
      grid: {
        vertLines: { color: "rgba(255, 255, 255, 0.055)" },
        horzLines: { color: "rgba(255, 255, 255, 0.055)" },
      },
      crosshair: {
        vertLine: { color: "rgba(240, 135, 38, 0.45)" },
        horzLine: { color: "rgba(240, 135, 38, 0.45)" },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (t: unknown) => fmtTick.format(new Date(Number(t) * 1000)),
      },
      localization: {
        timeFormatter: (t: unknown) => fmtFull.format(new Date(Number(t) * 1000)),
      },
    });
    const series = chart.addCandlestickSeries({
      upColor: "#22C55E",
      downColor: "#D93B16",
      wickUpColor: "#22C55E",
      wickDownColor: "#D93B16",
      borderVisible: false,
      priceFormat: candlePriceFormat(symbol),
    });

    let alive = true;
    let firstLoad = true;
    const loadCandles = async () => {
      try {
        const rows = await apiGet<Candle[]>(`/markets/${symbol}/candles?limit=300`);
        if (!alive) return;
        // Grafik çizimi için sayıya çevrilir (para hesabı yapılmaz)
        const byTime = new Map<number, { time: number; open: number; high: number; low: number; close: number }>();
        for (const r of rows) {
          const time = toSeconds(r.open_time);
          if (Number.isNaN(time)) continue;
          byTime.set(time, {
            time,
            open: Number(r.open),
            high: Number(r.high),
            low: Number(r.low),
            close: Number(r.close),
          });
        }
        const data = [...byTime.values()].sort((a, b) => a.time - b.time);
        series.setData(data as never); // time tipi kütüphanede özel bir sayı tipi
        if (firstLoad) {
          chart.timeScale().fitContent();
          firstLoad = false;
        }
        setCandleError("");
      } catch (e) {
        if (alive) setCandleError(e instanceof ApiError ? e.code : "GENERIC");
      }
    };
    void loadCandles();
    const refreshTimer = setInterval(() => {
      void loadCandles();
    }, CANDLE_REFRESH_MS);

    const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }));
    ro.observe(el);

    return () => {
      alive = false;
      clearInterval(refreshTimer);
      ro.disconnect();
      chart.remove();
    };
  }, [symbol]);

  const openPositions = useMemo(() => (pf ? pf.positions.filter(hasQuantity) : []), [pf]);
  const dustPositions = useMemo(
    () => openPositions.filter((p) => isDustPosition(p.quantity, stepSizes[p.symbol])),
    [openPositions, stepSizes]
  );

  // Grafik için sayıya çevrilir (sadece çizim)
  const pieSlices = useMemo(() => {
    if (!pf) return [];
    const rows = [
      { name: en ? "Cash (USDT)" : "Nakit (USDT)", value: Number(pf.cash) },
      ...openPositions.map((p) => ({ name: getBaseAsset(p.symbol), value: Number(p.market_value) })),
    ].filter((r) => r.value > 0);

    const total = rows.reduce((acc, r) => acc + r.value, 0);
    if (total <= 0) return [];

    const circumference = 2 * Math.PI * 65;
    let offset = 0;
    return rows.map((r, i) => {
      const ratio = r.value / total;
      const length = ratio * circumference;
      const slice = {
        ...r,
        color: COLORS[i % COLORS.length],
        percent: ratio * 100,
        length,
        circumference,
        offset,
      };
      offset += length;
      return slice;
    });
  }, [pf, openPositions, en]);

  const summary = pf
    ? [
        { label: en ? "Cash (USDT)" : "Nakit (USDT)", value: pf.cash, signed: false, featured: false },
        { label: en ? "Total Equity (USDT)" : "Toplam değer (USDT)", value: pf.equity, signed: false, featured: true },
        ...(pf.net_deposits !== undefined
          ? [{ label: en ? "Net Deposits (USDT)" : "Yatırılan (USDT)", value: pf.net_deposits, signed: false, featured: false }]
          : []),
        { label: en ? "Realized PnL (USDT)" : "Gerçekleşmiş K/Z (USDT)", value: pf.realized_pnl, signed: true, featured: false },
        { label: en ? "Unrealized PnL (USDT)" : "Gerçekleşmemiş K/Z (USDT)", value: pf.unrealized_pnl, signed: true, featured: false },
      ]
    : [];

  return (
    <section className="market-page">
      <div className="market-heading">
        <h1>{en ? "Portfolio" : "Portföy"}</h1>
        <p>
          {en ? "Your assets and profit/loss performance." : "Varlıkların ve kâr/zarar durumun."}
          {pf &&
            (en
              ? ` Last valuation: ${fmtFull.format(toDate(pf.valued_at))}`
              : ` Son değerleme: ${fmtFull.format(toDate(pf.valued_at))}`)}
        </p>
      </div>

      {pfError && <p className="order-error">{formatPortfolioError(pfError, "PORTFOLIO", en)}</p>}
      {!pf && !pfError && <p>{en ? "Loading..." : "Yükleniyor..."}</p>}

      {pf && (
        <>
          {/* Özet kartları */}
          <div className="portfolio-kpi-grid">
            {summary.map((c) => (
              <div key={c.label} className={`portfolio-kpi-card${c.featured ? " is-featured" : ""}`}>
                <div className="portfolio-kpi-label">{c.label}</div>
                <div className={`portfolio-kpi-value ${c.signed ? signClass(c.value) : ""}`}>
                  {money(c.value)}
                </div>
              </div>
            ))}
          </div>

          {/* Pozisyonlar */}
          <h2 className="portfolio-section-title">{en ? "Positions" : "Pozisyonlar"}</h2>
          <div className="market-table-wrapper">
            <table className="market-table">
              <thead>
                <tr>
                  <th>Coin</th>
                  <th className="num-col">{en ? "Quantity" : "Miktar"}</th>
                  <th className="num-col">{en ? "Avg. Cost (USDT)" : "Ort. maliyet (USDT)"}</th>
                  <th className="num-col">{en ? "Market Value (USDT)" : "Piyasa değeri (USDT)"}</th>
                  <th className="num-col">{en ? "Unrealized PnL (USDT)" : "Gerçekleşmemiş K/Z (USDT)"}</th>
                  <th className="num-col">{en ? "PnL %" : "K/Z %"}</th>
                  <th>{en ? "Action" : "İşlem"}</th>
                </tr>
              </thead>
              <tbody>
                {openPositions.map((p) => {
                  const dust = isDustPosition(p.quantity, stepSizes[p.symbol]);
                  const roi = calcPositionRoiPct(p.avg_cost, p.quantity, p.unrealized_pnl);
                  const roiText =
                    roi === null
                      ? "—"
                      : `${roi.gt(0) ? "+" : ""}${roi.toFixed(2)}%`;
                  return (
                    <tr key={p.symbol}>
                      <td>
                        <div className="market-coin-cell">
                          <CoinIcon symbol={p.symbol} size={22} />
                          <div>
                            <strong>{formatPair(p.symbol)}</strong>
                            {dust && (
                              <span
                                title={
                                  en
                                    ? "Below minimum exchange step size, cannot be sold."
                                    : "Bu miktar borsanın minimum adımının altında, satılamaz."
                                }
                                className="portfolio-dust-badge"
                              >
                                {en ? "dust" : "kırıntı"}
                              </span>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="num-col">{qty(p.quantity)}</td>
                      <td className="num-col">{money(p.avg_cost, digitsOf(p.symbol))}</td>
                      <td className="num-col">{money(p.market_value)}</td>
                      <td className={`num-col ${signClass(p.unrealized_pnl)}`}>{money(p.unrealized_pnl)}</td>
                      <td
                        className={`num-col ${roi !== null ? signClass(roi.toFixed()) : ""}`}
                        data-testid={`position-roi-${p.symbol}`}
                      >
                        {roiText}
                      </td>
                      <td>
                        <Link
                          to={dust ? `/market?symbol=${p.symbol}` : `/market?symbol=${p.symbol}&side=SELL`}
                          className="portfolio-quick-action-btn"
                        >
                          {dust ? (en ? "Market" : "Piyasa") : en ? "Sell" : "Sat"}
                        </Link>
                      </td>
                    </tr>
                  );
                })}
                {openPositions.length === 0 && (
                  <tr>
                    <td colSpan={7} className="table-empty-cell">{en ? "No open positions yet." : "Henüz pozisyonun yok."}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {/* Satılamayan kırıntılar */}
          {dustPositions.length > 0 && (
            <div className="portfolio-dust-card">
              <strong>{en ? "Unsellable Dust" : "Satılamayan kırıntı"}</strong>
              <p style={{ margin: "6px 0" }}>
                {en
                  ? "The following amounts are below the exchange minimum step size and cannot be sold:"
                  : "Aşağıdaki miktarlar borsanın minimum adım değerinin altında olduğu için satılamaz:"}
              </p>
              <ul style={{ margin: 0 }}>
                {dustPositions.map((p) => (
                  <li key={p.symbol}>
                    {getBaseAsset(p.symbol)}: {qty(p.quantity)} (≈ {money(p.market_value, 4)} USDT)
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {/* Pasta ve değer grafiği */}
      <div className="portfolio-chart-grid">
        <div className="portfolio-card">
          <h3>{en ? "Asset Allocation" : "Varlık dağılımı"}</h3>
          {pieSlices.length === 0 ? (
            <p>{en ? "No assets to display." : "Gösterilecek varlık yok."}</p>
          ) : (
            <div className="portfolio-alloc-wrap">
              <svg width="180" height="180" viewBox="0 0 180 180" style={{ flexShrink: 0 }}>
                <circle
                  cx="90"
                  cy="90"
                  r="65"
                  fill="transparent"
                  stroke="#1b1919"
                  strokeWidth="28"
                />
                <g transform="rotate(-90 90 90)">
                  {pieSlices.map((s) => (
                    <circle
                      key={s.name}
                      cx="90"
                      cy="90"
                      r="65"
                      fill="transparent"
                      stroke={s.color}
                      strokeWidth="28"
                      strokeDasharray={`${s.length} ${s.circumference}`}
                      strokeDashoffset={-s.offset}
                    >
                      <title>{`${s.name}: ${money(String(s.value))} USDT (%${s.percent.toFixed(1)})`}</title>
                    </circle>
                  ))}
                </g>
              </svg>
              <div className="portfolio-alloc-legend">
                {pieSlices.map((s) => (
                  <div key={s.name} className="portfolio-alloc-row">
                    <span
                      className="portfolio-alloc-swatch"
                      style={{ background: s.color }}
                    />
                    <span>{s.name}:</span>
                    <strong>{money(String(s.value))} USDT</strong>
                    <span className="text-muted-sm">(%{s.percent.toFixed(1)})</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="portfolio-card">
          <div className="chart-header-row">
            <h3>
              {(() => {
                const active = HISTORY_RANGES.find((r) => r.value === historyRange) ?? HISTORY_RANGES[1];
                return en
                  ? `Portfolio Equity (${active.titleEn}, TRT)`
                  : `Portföy değeri (${active.titleTr}, Türkiye saati)`;
              })()}
            </h3>
            <div className="chart-range-group" role="group" data-testid="equity-range-selector" aria-label={en ? "Equity history range" : "Değer geçmişi aralığı"}>
              {HISTORY_RANGES.map((r) => (
                <button
                  key={r.value}
                  type="button"
                  className={`chart-range-btn${historyRange === r.value ? " active" : ""}`}
                  aria-pressed={historyRange === r.value}
                  onClick={() => setHistoryRange(r.value)}
                >
                  {en ? r.labelEn : r.labelTr}
                </button>
              ))}
            </div>
          </div>
          {histError && <p className="order-error">{formatPortfolioError(histError, "HISTORY", en)}</p>}
          {!histError && history.length === 0 ? (
            <p>{en ? "No equity history yet." : "Henüz değer geçmişi yok."}</p>
          ) : (
            <div ref={equityChartRef} style={{ width: "100%", height: 260 }} />
          )}
        </div>
      </div>

      {/* Mum grafiği */}
      <div className="portfolio-card">
        <h3 style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span>{en ? "Candlestick Chart" : "Mum grafiği"}</span>{" "}
          <select
            className="select-input"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            disabled={symbols.length === 0}
          >
            {symbols.map((s) => (
              <option key={s} value={s}>
                {formatPair(s)}
              </option>
            ))}
          </select>
        </h3>
        {candleError && <p className="order-error">{formatPortfolioError(candleError, "CANDLES", en)}</p>}
        <div
          ref={chartRef}
          data-testid="candlestick-chart"
          data-price-precision={symbol ? candlePriceFormat(symbol).precision : 2}
          style={{ width: "100%", height: 320 }}
        />
        <p className="portfolio-chart-credit">
          {en ? "Charting by:" : "Grafik altyapısı:"}{" "}
          <a
            href="https://www.tradingview.com/lightweight-charts/"
            target="_blank"
            rel="noreferrer"
          >
            TradingView Lightweight Charts™
          </a>
        </p>
      </div>
    </section>
  );
}
