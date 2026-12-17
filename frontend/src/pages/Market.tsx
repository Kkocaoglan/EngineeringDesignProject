import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import Decimal from "decimal.js";
import {
  ApiError,
  api,
  type OpenOrder,
  type PortfolioPosition,
  type PortfolioResponse,
  type PriceAlert,
} from "../api/client";
import { AlertModal } from "../components/AlertModal";
import { CoinIcon } from "../components/CoinIcon";
import {
  ALERT_TRIGGERED_EVENT,
  ORDER_UPDATED_EVENT,
} from "../components/LiveNotifications";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
import { useLiveStream, usePortfolioStream } from "../hooks/useLiveStream";
import {
  calcAvailableSellQty,
  calcReservedCash,
  formatMoney,
  formatPrice as fmt,
  formatQty,
  normalizeDecimalInput,
  validatePositiveDecimalInput,
  validatePriceInput,
} from "../utils/format";
import type { AlertEventPayload, OrderEventPayload } from "../utils/notifications";
import {
  applyQuoteUpdates,
  isCoinClosed as checkCoinClosed,
  mergeMarketRows,
  type CoinRow as Coin,
  type MarketRow,
} from "../utils/marketState";
import {
  buildOrderPayload,
  calcPercentInputValue,
  calcPreview,
  calcQuoteAmountPreview,
  digitsOf,
  floorToStep,
  formatOrderSuccess as successText,
  getOrderErrorMessage,
  type OrderOk,
  type OrderType,
} from "../utils/orderPreview";
import { filterCoinsByQuery, formatPair, getBaseAsset, getCoinName } from "../utils/symbols";

/* ---------- Ayarlar ---------- */
const ORDER_URL = "/api/orders";

/* ---------- Emir gönderme ---------- */
type SubmitResult =
  | { ok: true; data: OrderOk }
  | { ok: false; code: string; message: string };

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const BACKOFF = [1000, 2000, 4000]; // aynı anahtarla 1-2-4 sn arayla tekrar

async function submitOrder(
  body: object,
  key: string,
  side: "BUY" | "SELL",
  onChecking: () => void
): Promise<SubmitResult> {
  for (let i = 0; i <= BACKOFF.length; i++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 10_000); // 10 sn zaman aşımı
    try {
      const res = await fetch(ORDER_URL, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "Idempotency-Key": key },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      const data = await res.json().catch(() => null);
      if (res.ok) return { ok: true, data: data as OrderOk };
      if (res.status < 500) {
        // 4xx kesin sonuçtur, tekrar denenmez; backend'in ayrıntılı mesajı önceliklidir (#73, #160)
        const errObj = (data as { error?: { code?: string; message?: string } } | null)?.error;
        const code = errObj?.code ?? "UNKNOWN";
        return { ok: false, code, message: getOrderErrorMessage(code, errObj?.message, side) };
      }
      // 5xx: aşağıda aynı anahtarla tekrar denenir
    } catch {
      // zaman aşımı veya ağ hatası: tekrar denenir
    } finally {
      clearTimeout(timer);
    }
    if (i === BACKOFF.length) break;
    onChecking();
    await sleep(BACKOFF[i]);
  }
  return {
    ok: false,
    code: "UNKNOWN_OUTCOME",
    message: "Emrin sonucu doğrulanamadı. Geçmiş sayfasından kontrol et, tekrar göndermeden önce bekle.",
  };
}

/* ---------- Market sayfası ---------- */

export default function Market() {
  const { user, refreshMe } = useAuth();
  const { lang } = useLanguage();
  const en = lang === "en";
  const [searchParams] = useSearchParams();
  const initialSymbolParam = searchParams.get("symbol")?.toUpperCase() ?? null;
  const initialSideParam = searchParams.get("side")?.toUpperCase() === "SELL" ? "SELL" : "BUY";
  const [coins, setCoins] = useState<Coin[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [marketsError, setMarketsError] = useState<"retry" | "auth" | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [cash, setCash] = useState<string | null>(user?.available_cash ?? user?.cash ?? null);

  // Emir paneli (ilk sembol /markets gelince dinamik seçilir; URL parametresi varsa onu açar #186)
  const [selected, setSelected] = useState<string | null>(initialSymbolParam);
  const [orderType, setOrderType] = useState<OrderType>("MARKET");
  const [side, setSide] = useState<"BUY" | "SELL">(initialSideParam);
  const [inputMode, setInputMode] = useState<"QUANTITY" | "QUOTE_AMOUNT">("QUANTITY");
  const [quantity, setQuantity] = useState("");
  const [quoteAmount, setQuoteAmount] = useState("");
  const [targetPrice, setTargetPrice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const keyRef = useRef(crypto.randomUUID());

  // Pozisyonlar (null = henüz yüklenmedi/hata; yüklenene kadar Sat butonu kilitlenmez #160)
  const [positions, setPositions] = useState<PortfolioPosition[] | null>(null);

  // Açık emirler ve fiyat alarmları (#127)
  const [openOrders, setOpenOrders] = useState<OpenOrder[]>([]);
  const [openOrdersLoadError, setOpenOrdersLoadError] = useState(false);
  const [orderActionError, setOrderActionError] = useState("");
  const [cancellingOrderId, setCancellingOrderId] = useState<string | null>(null);

  const [alerts, setAlerts] = useState<PriceAlert[]>([]);
  const [alertsLoadError, setAlertsLoadError] = useState(false);
  const [alertActionError, setAlertActionError] = useState("");
  const [cancellingAlertId, setCancellingAlertId] = useState<string | null>(null);
  const [clearingTriggeredAlerts, setClearingTriggeredAlerts] = useState(false);
  const [alertModalSymbol, setAlertModalSymbol] = useState<string | null>(null);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const nextCash = user?.available_cash ?? user?.cash ?? null;
    if (nextCash !== null) setCash(nextCash);
  }, [user?.available_cash, user?.cash]);

  usePortfolioStream<PortfolioResponse>((data) => {
    if (Array.isArray(data?.positions)) {
      setPositions(data.positions);
    }
  });

  // Açık emirleri, alarmları ve pozisyonları yükle; SSE olaylarıyla canlı güncelle
  useEffect(() => {
    let alive = true;
    api
      .getPortfolio()
      .then((pf) => {
        if (alive && Array.isArray(pf?.positions)) {
          setPositions(pf.positions);
        }
      })
      .catch(() => {
        /* portföy geçici alınamazsa backend yine doğrular */
      });

    api
      .listOrders("OPEN")
      .then((rows) => {
        if (alive && Array.isArray(rows)) {
          setOpenOrders(rows);
          setOpenOrdersLoadError(false);
        }
      })
      .catch(() => {
        if (alive) setOpenOrdersLoadError(true);
      });

    api
      .listAlerts()
      .then((rows) => {
        if (alive && Array.isArray(rows)) {
          setAlerts(rows);
          setAlertsLoadError(false);
        }
      })
      .catch(() => {
        if (alive) setAlertsLoadError(true);
      });

    const onOrderUpdated = (ev: Event) => {
      const updated = (ev as CustomEvent<OrderEventPayload>).detail;
      if (!updated) return;
      setOpenOrders((prev) => {
        if (updated.status === "OPEN") {
          return prev.some((o) => o.order_id === updated.order_id)
            ? prev.map((o) => (o.order_id === updated.order_id ? updated : o))
            : [updated, ...prev];
        }
        return prev.filter((o) => o.order_id !== updated.order_id);
      });
    };

    const onAlertTriggered = (ev: Event) => {
      const triggered = (ev as CustomEvent<AlertEventPayload>).detail;
      if (!triggered) return;
      setAlerts((prev) => {
        const exists = prev.some((a) => a.id === triggered.id);
        return exists
          ? prev.map((a) => (a.id === triggered.id ? triggered : a))
          : [triggered, ...prev];
      });
    };

    window.addEventListener(ORDER_UPDATED_EVENT, onOrderUpdated);
    window.addEventListener(ALERT_TRIGGERED_EVENT, onAlertTriggered);

    return () => {
      alive = false;
      window.removeEventListener(ORDER_UPDATED_EVENT, onOrderUpdated);
      window.removeEventListener(ALERT_TRIGGERED_EVENT, onAlertTriggered);
    };
  }, []);

  // Canlı SSE veri akışı (Rehber 2.5 & 2.10 - useLiveStream)
  const { status, isLive, symbolsClosed, hasMarketStatus } = useLiveStream((quotes) => {
    if (quotes.length === 0) return;
    setMarketsError(null);
    setCoins((prev) => applyQuoteUpdates(prev, quotes));
  });

  // Fiyatlar backend'den: ilk liste (401/403'te durur, 5xx/ağ hatasında artan aralıkla dener)
  useEffect(() => {
    const RETRY_DELAYS_MS = [2000, 4000, 8000, 30000];
    let alive = true;
    let attempt = 0;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let controller: AbortController | null = null;

    const fetchMarkets = () => {
      controller = new AbortController();
      fetch("/api/markets", { signal: controller.signal })
        .then(async (r) => {
          if (r.status === 401 || r.status === 403) {
            throw new Error("AUTH_STOP");
          }
          if (!r.ok) {
            throw new Error("RETRYABLE");
          }
          return (await r.json()) as MarketRow[];
        })
        .then((rows) => {
          if (!alive || !Array.isArray(rows)) return;
          attempt = 0;
          setMarketsError(null);
          setCoins((prev) => mergeMarketRows(rows, prev));
        })
        .catch((err: unknown) => {
          if (!alive || (err instanceof DOMException && err.name === "AbortError")) return;
          if (err instanceof Error && err.message === "AUTH_STOP") {
            setMarketsError("auth");
            return;
          }
          setMarketsError("retry");
          const delay = RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)];
          attempt += 1;
          retryTimer = setTimeout(fetchMarkets, delay);
        });
    };

    fetchMarkets();

    return () => {
      alive = false;
      if (retryTimer !== null) clearTimeout(retryTimer);
      controller?.abort();
    };
  }, []);

  const isCoinClosed = (coin: Coin) =>
    checkCoinClosed(coin, isLive, hasMarketStatus, symbolsClosed);

  const activeSymbol =
    selected && coins.some((c) => c.symbol === selected) ? selected : (coins[0]?.symbol ?? null);
  const filteredCoins = filterCoinsByQuery(coins, searchQuery);
  const selectedCoin = coins.find((c) => c.symbol === activeSymbol) ?? null;
  const isSelectedClosed = selectedCoin !== null && isCoinClosed(selectedCoin);
  const isSelectedTradeable = Boolean(selectedCoin && isLive && !isSelectedClosed);
  // Alışta ask, satışta bid (string olarak, sözleşme gereği)
  const effectiveSide: "BUY" | "SELL" = orderType === "STOP" ? "SELL" : side;
  const livePrice = selectedCoin ? (effectiveSide === "BUY" ? selectedCoin.ask : selectedCoin.bid) : null;
  const targetPriceValidation =
    orderType !== "MARKET" && targetPrice.trim() !== ""
      ? validatePriceInput(targetPrice)
      : null;
  const previewPrice =
    orderType === "MARKET"
      ? livePrice
      : targetPriceValidation?.valid
        ? targetPriceValidation.normalized
        : null;
  const reservedCash = calcReservedCash(user?.cash, user?.available_cash);
  const selectedPosition =
    selectedCoin && positions !== null
      ? positions.find((p) => p.symbol === selectedCoin.symbol) ?? null
      : null;
  const openSellQtyForSelected = selectedCoin
    ? openOrders
        .filter((o) => o.symbol === selectedCoin.symbol && o.side === "SELL" && o.status === "OPEN")
        .map((o) => o.quantity)
    : [];
  const sellPositionInfo =
    positions !== null
      ? calcAvailableSellQty(selectedPosition?.quantity, openSellQtyForSelected)
      : null;
  const maxSellQty =
    sellPositionInfo !== null && selectedCoin?.step_size
      ? (() => {
          try {
            const step = new Decimal(selectedCoin.step_size);
            if (!step.isFinite() || step.lte(0)) return null;
            const max = floorToStep(sellPositionInfo.available, step);
            return max.gt(0) ? { max, dec: step.decimalPlaces() } : null;
          } catch {
            return null;
          }
        })()
      : null;
  const canUseQuoteAmount = orderType === "MARKET" && effectiveSide === "BUY";
  const activeInputMode: "QUANTITY" | "QUOTE_AMOUNT" = canUseQuoteAmount ? inputMode : "QUANTITY";
  const amountInputError =
    activeInputMode === "QUOTE_AMOUNT"
      ? validatePositiveDecimalInput(quoteAmount, "QUOTE_AMOUNT", en)
      : validatePositiveDecimalInput(quantity, "QUANTITY", en);
  const hasExchangeRules = Boolean(selectedCoin?.step_size && selectedCoin?.fee_rate);
  const preview =
    selectedCoin && previewPrice !== null && hasExchangeRules
      ? activeInputMode === "QUOTE_AMOUNT"
        ? calcQuoteAmountPreview(
            previewPrice,
            quoteAmount,
            {
              stepSize: selectedCoin.step_size,
              minQty: selectedCoin.min_qty,
              minNotional: selectedCoin.min_notional,
              feeRate: selectedCoin.fee_rate,
            },
            cash
          )
        : calcPreview(
            effectiveSide,
            previewPrice,
            quantity,
            {
              stepSize: selectedCoin.step_size,
              minQty: selectedCoin.min_qty,
              minNotional: selectedCoin.min_notional,
              feeRate: selectedCoin.fee_rate,
            },
            cash,
            sellPositionInfo !== null ? sellPositionInfo.available.toFixed() : null
          )
      : null;

  function selectCoin(symbol: string) {
    setSelected(symbol);
    setQuantity("");
    setQuoteAmount("");
    setTargetPrice("");
    setError("");
    setSuccess("");
    keyRef.current = crypto.randomUUID(); // her form açılışında yeni anahtar
  }

  function changeOrderType(next: OrderType) {
    setOrderType(next);
    if (next === "STOP") {
      setSide("SELL");
    }
    setError("");
    setSuccess("");
    keyRef.current = crypto.randomUUID();
  }

  function changeInputMode(next: "QUANTITY" | "QUOTE_AMOUNT") {
    setInputMode(next);
    setError("");
    setSuccess("");
    keyRef.current = crypto.randomUUID();
  }

  function applyPercent(percent: 25 | 50 | 75 | 100) {
    if (!selectedCoin) return;
    const nextVal = calcPercentInputValue({
      mode: activeInputMode,
      side: effectiveSide,
      percent,
      price: previewPrice,
      stepSize: selectedCoin.step_size,
      feeRate: selectedCoin.fee_rate,
      cash,
      availablePosition: sellPositionInfo !== null ? sellPositionInfo.available.toFixed() : null,
    });
    if (nextVal === null) return;
    setError("");
    setSuccess("");
    if (activeInputMode === "QUOTE_AMOUNT") {
      setQuoteAmount(nextVal);
    } else {
      setQuantity(nextVal);
    }
  }

  async function handleSubmit() {
    const needsLiveMarket = orderType === "MARKET";
    if (
      submitting ||
      (needsLiveMarket && (!isLive || !isSelectedTradeable)) ||
      !preview ||
      preview.tooSmall ||
      preview.belowMinQty ||
      preview.belowMinNotional ||
      preview.insufficient ||
      !selectedCoin ||
      previewPrice === null
    ) {
      return;
    }
    setSubmitting(true);
    setError("");
    setSuccess("");

    const payload =
      activeInputMode === "QUOTE_AMOUNT"
        ? buildOrderPayload({
            symbol: selectedCoin.symbol,
            side: "BUY",
            type: "MARKET",
            quoteAmount: new Decimal(normalizeDecimalInput(quoteAmount)).toFixed(),
            expectedPrice: livePrice,
          })
        : buildOrderPayload({
            symbol: selectedCoin.symbol,
            side: effectiveSide,
            type: orderType,
            quantity: preview.qty.toFixed(preview.dec), // string
            expectedPrice: livePrice,
            limitPrice:
              orderType === "LIMIT" && targetPriceValidation?.valid
                ? targetPriceValidation.normalized
                : null,
            stopPrice:
              orderType === "STOP" && targetPriceValidation?.valid
                ? targetPriceValidation.normalized
                : null,
          });

    const result = await submitOrder(payload, keyRef.current, effectiveSide, () => setChecking(true));

    setChecking(false);
    setSubmitting(false);

    if (result.ok) {
      keyRef.current = crypto.randomUUID();
      setQuantity("");
      setQuoteAmount("");
      if (orderType !== "MARKET") {
        setTargetPrice("");
      }
      if (result.data.cash_after) {
        // Açık limit emirlerinde ayrılmış bakiye varsa piyasa emri sonrası onu koru; refreshMe kesin değeri getirir
        if (reservedCash) {
          try {
            const avail = new Decimal(result.data.cash_after).minus(reservedCash);
            setCash(avail.gt(0) ? avail.toFixed(8) : "0.00000000");
          } catch {
            setCash(result.data.cash_after);
          }
        } else {
          setCash(result.data.cash_after);
        }
      }
      if (result.data.status === "OPEN" && result.data.order_id) {
        const createdOrder: OpenOrder = {
          order_id: result.data.order_id,
          status: "OPEN",
          type: result.data.type ?? orderType,
          side: result.data.side ?? effectiveSide,
          symbol: result.data.symbol,
          quantity: result.data.quantity,
          limit_price: result.data.limit_price ?? (orderType === "LIMIT" ? targetPrice.trim() : null),
          stop_price: result.data.stop_price ?? (orderType === "STOP" ? targetPrice.trim() : null),
          reject_reason: null,
          trade_id: null,
          created_at: result.data.created_at ?? "",
        };
        setOpenOrders((prev) => [createdOrder, ...prev.filter((o) => o.order_id !== createdOrder.order_id)]);
      }
      setSuccess(successText(result.data));
      refreshMe();
      api
        .getPortfolio()
        .then((pf) => {
          if (Array.isArray(pf?.positions)) setPositions(pf.positions);
        })
        .catch(() => {
          /* SSE günceller */
        });
    } else {
      // Kesin sonuç geldiyse yeni emir için yeni anahtar; belirsizse aynısı kalır
      if (result.code !== "UNKNOWN_OUTCOME") keyRef.current = crypto.randomUUID();
      setError(result.message);
    }
  }

  async function handleCancelOrder(orderId: string) {
    setCancellingOrderId(orderId);
    setOrderActionError("");
    try {
      await api.cancelOrder(orderId);
      setOpenOrders((prev) => prev.filter((o) => o.order_id !== orderId));
      refreshMe();
    } catch (err) {
      setOrderActionError(
        err instanceof ApiError
          ? err.message
          : en
            ? "Could not cancel order."
            : "Emir iptal edilemedi."
      );
    } finally {
      setCancellingOrderId(null);
    }
  }

  async function handleCancelAlert(alertId: string) {
    setCancellingAlertId(alertId);
    setAlertActionError("");
    try {
      await api.cancelAlert(alertId);
      setAlerts((prev) => prev.filter((a) => a.id !== alertId));
    } catch (err) {
      setAlertActionError(
        err instanceof ApiError
          ? err.message
          : en
            ? "Could not cancel alert."
            : "Alarm iptal edilemedi."
      );
    } finally {
      setCancellingAlertId(null);
    }
  }

  async function handleClearTriggeredAlerts() {
    setClearingTriggeredAlerts(true);
    setAlertActionError("");
    try {
      await api.clearTriggeredAlerts();
      setAlerts((prev) => prev.filter((a) => a.status !== "TRIGGERED"));
    } catch (err) {
      setAlertActionError(
        err instanceof ApiError
          ? err.message
          : en
            ? "Could not clear triggered alerts."
            : "Tetiklenen alarmlar temizlenemedi."
      );
    } finally {
      setClearingTriggeredAlerts(false);
    }
  }

  const alertModalCoin = alertModalSymbol
    ? coins.find((c) => c.symbol === alertModalSymbol) ?? null
    : null;
  const activeAlerts = alerts.filter((a) => a.status === "ACTIVE");
  const triggeredAlerts = alerts.filter((a) => a.status === "TRIGGERED");

  return (
    <section className="market-page">
      <div className="market-heading">
        <h1>{en ? "Markets" : "Piyasa"}</h1>
        <p>{en ? "Track the cryptocurrency market in real time." : "Kripto para piyasasını canlı takip et."}</p>
      </div>

      <div className="market-notice">
        <span
          className={`status-dot ${
            isLive
              ? "status-dot-live"
              : status === "Bağlanıyor..." || status === "Yeniden bağlanıyor..."
                ? "status-dot-warn"
                : "status-dot-down"
          }`}
          aria-hidden="true"
        />
        {en
          ? `Stream status: ${isLive ? "Live connection active" : status}. ${
              !isLive ? "Live price feed disconnected." : "Select a coin from the table to place an order."
            }`
          : `Veri durumu: ${status}. ${
              !isLive ? "Canlı fiyat akışı kesildi." : "Emir vermek için tablodan bir coin seç."
            }`}
      </div>

      <div className="market-grid">
        <div className="market-table-column">
          <div className="market-search-bar">
            <input
              id="market-search"
              type="search"
              className="market-search-input"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={en ? "Search coin (e.g. BTC, DOGE)..." : "Coin ara (örn. BTC, DOGE)..."}
              aria-label={en ? "Search coin" : "Coin ara"}
            />
          </div>
          <div className="market-table-wrapper">
          <table className="market-table">
            <thead>
              <tr>
                <th>Coin</th>
                <th className="num-col">{en ? "Buy (ask)" : "Alış (ask)"}</th>
                <th className="num-col">{en ? "Sell (bid)" : "Satış (bid)"}</th>
                <th className="num-col">Spread</th>
                <th>{en ? "Last update" : "Son güncelleme"}</th>
                <th>{en ? "Alert" : "Alarm"}</th>
              </tr>
            </thead>
            <tbody>
              {filteredCoins.map((coin) => {
                const seconds =
                  coin.received_at !== null
                    ? Math.max(0, Math.round((now - Date.parse(coin.received_at)) / 1000))
                    : null;
                const d = digitsOf(coin.symbol);
                const effect = coin.dir ? `flash-${coin.dir} price-${coin.dir}` : "";
                const coinClosed = isCoinClosed(coin);
                const pair = formatPair(coin.symbol);
                const baseAsset = getBaseAsset(coin.symbol);

                return (
                  <tr
                    key={coin.symbol}
                    onClick={() => selectCoin(coin.symbol)}
                    className={activeSymbol === coin.symbol ? "row-selected" : ""}
                    style={{
                      cursor: "pointer",
                    }}
                  >
                    <td>
                      <div className="market-coin-cell">
                        <CoinIcon symbol={coin.symbol} />
                        <div className="market-coin-info">
                          <strong>{pair}</strong>
                          <span className="market-coin-name">{getCoinName(coin.symbol)}</span>
                          {!isLive ? (
                            <span className="market-row-closed">
                              {en ? "Offline — trading halted" : "Bağlantı yok — işleme kapalı"}
                            </span>
                          ) : coinClosed ? (
                            <span className="market-row-closed">{en ? "Trading closed" : "İşleme kapalı"}</span>
                          ) : null}
                        </div>
                      </div>
                    </td>
                    <td key={`ask-${coin.tick}`} className={`num-col ${effect}`}>{fmt(coin.ask, d)}</td>
                    <td key={`bid-${coin.tick}`} className={`num-col ${effect}`}>{fmt(coin.bid, d)}</td>
                    <td className="num-col">{fmt(coin.spread, 6)}</td>
                    <td>
                      {seconds === null ? "—" : en ? `${seconds}s ago` : `${seconds} sn önce`}
                      {!isLive ? (
                        <span className="market-row-closed">
                          {en ? " (No live data)" : " (Canlı veri yok)"}
                        </span>
                      ) : coinClosed ? (
                        <span className="market-row-closed">
                          {en ? " (Trading closed)" : " (İşleme kapalı)"}
                        </span>
                      ) : null}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="alert-bell-btn"
                        aria-label={
                          en
                            ? `Set price alert for ${baseAsset}`
                            : `${baseAsset} fiyat alarmı kur`
                        }
                        title={en ? "Set price alert" : "Fiyat alarmı kur"}
                        onClick={(e) => {
                          e.stopPropagation();
                          setAlertModalSymbol(coin.symbol);
                        }}
                      >
                        🔔
                      </button>
                    </td>
                  </tr>
                );
              })}
              {coins.length > 0 && filteredCoins.length === 0 && (
                <tr>
                  <td colSpan={6} className="table-empty-cell">
                    {en ? "No matching coins found." : "Aramaya uygun coin bulunamadı."}
                  </td>
                </tr>
              )}
              {coins.length === 0 && (
                <tr>
                  <td colSpan={6} className="table-empty-cell">
                    {marketsError === "auth"
                      ? en
                        ? "Authorization required to load market data."
                        : "Piyasa verisi için oturum veya yetki gerekli."
                      : marketsError === "retry"
                        ? en
                          ? "Failed to load market data, retrying..."
                          : "Piyasa verisi alınamadı, yeniden deneniyor..."
                        : en
                          ? "Loading market data..."
                          : "Piyasa verisi yükleniyor..."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          </div>
        </div>

        {selectedCoin && (
          <div className="order-form">
            <h2>
              {formatPair(selectedCoin.symbol)} {en ? "Order" : "emri"}
            </h2>

            <div className="order-type-tabs" role="tablist" aria-label={en ? "Order type" : "Emir türü"}>
              <button
                type="button"
                role="tab"
                aria-selected={orderType === "MARKET"}
                className={`order-type-btn ${orderType === "MARKET" ? "active" : ""}`}
                onClick={() => changeOrderType("MARKET")}
              >
                {en ? "Market" : "Piyasa"}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={orderType === "LIMIT"}
                className={`order-type-btn ${orderType === "LIMIT" ? "active" : ""}`}
                onClick={() => changeOrderType("LIMIT")}
              >
                Limit
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={orderType === "STOP"}
                className={`order-type-btn ${orderType === "STOP" ? "active" : ""}`}
                onClick={() => changeOrderType("STOP")}
              >
                {en ? "Stop-loss" : "Stop-zarar"}
              </button>
            </div>

            <div className="order-side-tabs">
              <button
                type="button"
                className={`order-side-btn ${effectiveSide === "BUY" ? "active-buy" : ""}`}
                onClick={() => setSide("BUY")}
                disabled={orderType === "STOP" || effectiveSide === "BUY"}
              >
                {en ? "Buy" : "Al"}
              </button>
              <button
                type="button"
                className={`order-side-btn ${effectiveSide === "SELL" ? "active-sell" : ""}`}
                onClick={() => setSide("SELL")}
                disabled={effectiveSide === "SELL"}
              >
                {en ? "Sell" : "Sat"}
              </button>
            </div>

            {orderType === "STOP" && (
              <p className="order-warning" style={{ marginBottom: 10 }}>
                {en
                  ? "Stop-loss orders are available for Sell only."
                  : "Stop-zarar emri yalnızca satış (Sat) yönünde açılabilir."}
              </p>
            )}

            <p className="order-meta">
              {en ? "Price" : "Fiyat"}: {fmt(livePrice, digitsOf(selectedCoin.symbol))} USDT
            </p>
            {effectiveSide === "BUY" ? (
              <>
                <p className="order-meta">
                  {en ? "Balance" : "Bakiye"}: {cash === null ? "—" : fmt(cash, 2)} USDT
                </p>
                {reservedCash && (
                  <p className="order-warning" style={{ margin: "-10px 0 12px" }}>
                    {en
                      ? `${formatMoney(reservedCash.toFixed(2))} USDT reserved in open orders`
                      : `${formatMoney(reservedCash.toFixed(2))} USDT emirlerde ayrılmış`}
                  </p>
                )}
              </>
            ) : (
              <>
                <p className="order-meta" data-testid="sell-available-balance">
                  {en ? "Available" : "Elinizde"}:{" "}
                  {sellPositionInfo === null
                    ? "—"
                    : `${formatQty(sellPositionInfo.available.toFixed())} ${getBaseAsset(selectedCoin.symbol)}`}
                  {maxSellQty && (
                    <>
                      {" · "}
                      <button
                        type="button"
                        className="order-max-btn"
                        onClick={() => setQuantity(maxSellQty.max.toFixed(maxSellQty.dec))}
                      >
                        {en ? "Max" : "En fazla"}
                      </button>
                    </>
                  )}
                </p>
                {sellPositionInfo && sellPositionInfo.reserved.gt(0) && (
                  <p className="order-warning" style={{ margin: "-10px 0 12px" }}>
                    {en
                      ? `${formatQty(sellPositionInfo.reserved.toFixed())} ${getBaseAsset(selectedCoin.symbol)} reserved in open sell orders`
                      : `${formatQty(sellPositionInfo.reserved.toFixed())} ${getBaseAsset(selectedCoin.symbol)} açık satış emirlerinde ayrılmış`}
                  </p>
                )}
              </>
            )}

            {orderType !== "MARKET" && (
              <label className="order-field-label">
                {orderType === "LIMIT"
                  ? en
                    ? "Limit Price (USDT)"
                    : "Limit fiyatı (USDT)"
                  : en
                    ? "Stop Price (USDT)"
                    : "Stop fiyatı (USDT)"}{" "}
                <input
                  id="order-target-price"
                  value={targetPrice}
                  onChange={(e) => setTargetPrice(e.target.value)}
                  inputMode="decimal"
                  placeholder={fmt(livePrice, digitsOf(selectedCoin.symbol))}
                />
                {targetPriceValidation && !targetPriceValidation.valid && (
                  <span className="order-error" role="alert">
                    {targetPriceValidation.error}
                  </span>
                )}
              </label>
            )}

            {canUseQuoteAmount && (
              <div
                className="input-mode-tabs"
                role="tablist"
                data-testid="input-mode-toggle"
                aria-label={en ? "Order input mode" : "Emir giriş türü"}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeInputMode === "QUANTITY"}
                  className={`input-mode-btn ${activeInputMode === "QUANTITY" ? "active" : ""}`}
                  onClick={() => changeInputMode("QUANTITY")}
                >
                  {en
                    ? `Quantity (${getBaseAsset(selectedCoin.symbol)})`
                    : `Miktar (${getBaseAsset(selectedCoin.symbol)})`}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeInputMode === "QUOTE_AMOUNT"}
                  className={`input-mode-btn ${activeInputMode === "QUOTE_AMOUNT" ? "active" : ""}`}
                  onClick={() => changeInputMode("QUOTE_AMOUNT")}
                >
                  {en ? "Amount (USDT)" : "Tutar (USDT)"}
                </button>
              </div>
            )}

            {activeInputMode === "QUOTE_AMOUNT" ? (
              <label className="order-field-label">
                {en ? "Amount (USDT)" : "Tutar (USDT)"}{" "}
                <input
                  id="order-quote-amount"
                  value={quoteAmount}
                  onChange={(e) => setQuoteAmount(e.target.value)}
                  inputMode="decimal"
                  placeholder="100.00"
                />
                {amountInputError && (
                  <span className="order-error" role="alert">
                    {amountInputError}
                  </span>
                )}
              </label>
            ) : (
              <label className="order-field-label">
                {en ? "Quantity" : "Miktar"}{" "}
                <input
                  id="order-quantity"
                  value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                  inputMode="decimal"
                  placeholder="0.00"
                />
                {amountInputError && (
                  <span className="order-error" role="alert">
                    {amountInputError}
                  </span>
                )}
              </label>
            )}

            <div className="order-percent-row" data-testid="percent-buttons">
              {([25, 50, 75, 100] as const).map((pct) => {
                const canApply =
                  calcPercentInputValue({
                    mode: activeInputMode,
                    side: effectiveSide,
                    percent: pct,
                    price: previewPrice,
                    stepSize: selectedCoin.step_size,
                    feeRate: selectedCoin.fee_rate,
                    cash,
                    availablePosition:
                      sellPositionInfo !== null ? sellPositionInfo.available.toFixed() : null,
                  }) !== null;
                return (
                  <button
                    key={pct}
                    type="button"
                    className="order-percent-btn"
                    disabled={!canApply}
                    onClick={() => applyPercent(pct)}
                  >
                    %{pct}
                  </button>
                );
              })}
            </div>

            {preview && (
              <div className="order-preview">
                <div>
                  {activeInputMode === "QUOTE_AMOUNT"
                    ? en
                      ? `Est. Quantity: ${preview.qty.toFixed(preview.dec)} ${getBaseAsset(selectedCoin.symbol)}`
                      : `Tahmini miktar: ${preview.qty.toFixed(preview.dec)} ${getBaseAsset(selectedCoin.symbol)}`
                    : `${en ? "Quantity" : "Miktar"}: ${preview.qty.toFixed(preview.dec)}`}
                </div>
                <div>
                  {en ? "Fee" : "Komisyon"}: {formatMoney(preview.fee.toFixed(), 4)} USDT
                </div>
                <div>
                  {en ? "Total" : "Toplam"}: {formatMoney(preview.total.toFixed(), 2)} USDT
                </div>
                {preview.remaining !== null && (
                  <div>
                    {en ? "Remaining balance" : "Kalan bakiye"}:{" "}
                    {formatMoney(preview.remaining.toFixed(), 2)} USDT
                  </div>
                )}
                {preview.maxQty !== null && (
                  <div>
                    {en ? "Max" : "En fazla"}:{" "}
                    <button
                      type="button"
                      className="order-max-btn"
                      onClick={() => setQuantity(preview.maxQty!.toFixed(preview.dec))}
                    >
                      {preview.maxQty.toFixed(preview.dec)}
                    </button>
                  </div>
                )}
                {preview.rounded && !preview.tooSmall && (
                  <p className="order-warning">
                    {en
                      ? `Quantity rounded to ${preview.qty.toFixed(preview.dec)} per step size.`
                      : `Miktar adım değerine göre ${preview.qty.toFixed(preview.dec)} olarak yuvarlandı.`}
                  </p>
                )}
                {preview.tooSmall && (
                  <p className="order-error" role="alert">
                    {en ? "Quantity is below minimum step size." : "Miktar, en küçük adım değerinin altında."}
                  </p>
                )}
                {preview.belowMinQty && preview.minQty !== null && (
                  <p className="order-error" role="alert">
                    {en
                      ? `Minimum order quantity is ${preview.minQty.toFixed()}.`
                      : `En az emir miktarı ${preview.minQty.toFixed()} olmalıdır.`}
                  </p>
                )}
                {preview.belowMinNotional && preview.minNotional !== null && (
                  <p className="order-error" role="alert">
                    {en
                      ? `Order total must be at least ${preview.minNotional.toFixed()} USDT.`
                      : `Emir tutarı en az ${preview.minNotional.toFixed()} USDT olmalıdır.`}
                  </p>
                )}
                {preview.insufficient && (
                  <p className="order-error" role="alert">
                    {effectiveSide === "SELL"
                      ? en
                        ? "Insufficient coin balance."
                        : "Yetersiz coin bakiyesi."
                      : en
                        ? "Insufficient balance."
                        : "Yetersiz bakiye."}
                  </p>
                )}
              </div>
            )}

            {!isLive ? (
              <p className="order-error" role="alert">
                {en
                  ? `Live data unavailable, orders temporarily disabled. (${status})`
                  : `Canlı veri alınamıyor, emirler geçici olarak kapalı. (${status})`}
              </p>
            ) : isSelectedClosed ? (
              <p className="order-error" role="alert">
                {en ? "Trading is currently closed for this coin." : "Bu coin için işlem şu an kapalı."}
              </p>
            ) : null}

            <button
              type="button"
              className={`order-submit-btn ${effectiveSide === "BUY" ? "submit-buy" : "submit-sell"}`}
              onClick={handleSubmit}
              disabled={
                submitting ||
                (orderType === "MARKET" && (!isLive || !isSelectedTradeable)) ||
                !preview ||
                preview.tooSmall ||
                preview.belowMinQty ||
                preview.belowMinNotional ||
                preview.insufficient
              }
            >
              {checking
                ? en
                  ? "Checking outcome..."
                  : "Sonuç kontrol ediliyor..."
                : submitting
                  ? en
                    ? "Submitting..."
                    : "Gönderiliyor..."
                  : orderType === "MARKET"
                    ? en
                      ? "Place Order"
                      : "Emri ver"
                    : orderType === "LIMIT"
                      ? en
                        ? "Place Limit Order"
                        : "Limit Emri Ver"
                      : en
                        ? "Place Stop-Loss Order"
                        : "Stop-Zarar Emri Ver"}
            </button>

            {error && <p className="order-error">{error}</p>}
            {success && <p className="order-success">{success}</p>}
          </div>
        )}
      </div>

      {/* Açık emirlerim (#127) */}
      <div className="market-sub-section" data-testid="open-orders-section">
        <h2>{en ? "My Open Orders" : "Açık emirlerim"}</h2>
        {orderActionError && <p className="order-error">{orderActionError}</p>}
        <div className="market-table-wrapper">
          <table className="market-table">
            <thead>
              <tr>
                <th>Coin</th>
                <th>{en ? "Type" : "Tür"}</th>
                <th>{en ? "Side" : "Yön"}</th>
                <th className="num-col">{en ? "Quantity" : "Miktar"}</th>
                <th className="num-col">{en ? "Price (USDT)" : "Fiyat (USDT)"}</th>
                <th>{en ? "Action" : "İşlem"}</th>
              </tr>
            </thead>
            <tbody>
              {openOrders.map((o) => (
                <tr key={o.order_id}>
                  <td>
                    <div className="market-coin-cell">
                      <CoinIcon symbol={o.symbol} size={22} />
                      <strong>{formatPair(o.symbol)}</strong>
                    </div>
                  </td>
                  <td>{o.type === "STOP" ? (en ? "Stop-loss" : "Stop-zarar") : "Limit"}</td>
                  <td className={o.side === "BUY" ? "price-up" : "price-down"}>
                    {o.side === "BUY" ? (en ? "Buy" : "Alış") : en ? "Sell" : "Satış"}
                  </td>
                  <td className="num-col">{formatQty(o.quantity)}</td>
                  <td className="num-col">
                    {formatMoney(
                      o.type === "STOP" ? (o.stop_price ?? "0") : (o.limit_price ?? "0"),
                      digitsOf(o.symbol)
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-danger-sm"
                      disabled={cancellingOrderId === o.order_id}
                      onClick={() => handleCancelOrder(o.order_id)}
                    >
                      {cancellingOrderId === o.order_id
                        ? en
                          ? "Cancelling..."
                          : "İptal ediliyor..."
                        : en
                          ? "Cancel"
                          : "İptal"}
                    </button>
                  </td>
                </tr>
              ))}
              {openOrders.length === 0 && (
                <tr>
                  <td colSpan={6} className="table-empty-cell">
                    {openOrdersLoadError
                      ? en
                        ? "Failed to load open orders."
                        : "Açık emirler yüklenemedi."
                      : en
                        ? "No open orders."
                        : "Açık emriniz yok."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Alarmlarım (#127, #186) */}
      <div className="market-sub-section" data-testid="alerts-section">
        <div className="section-header-row">
          <h2>{en ? "My Price Alerts" : "Alarmlarım"}</h2>
          {triggeredAlerts.length > 0 && (
            <button
              type="button"
              className="btn-secondary btn-sm"
              data-testid="clear-triggered-alerts-btn"
              disabled={clearingTriggeredAlerts}
              onClick={handleClearTriggeredAlerts}
            >
              {clearingTriggeredAlerts
                ? en
                  ? "Clearing..."
                  : "Temizleniyor..."
                : en
                  ? "Clear Triggered"
                  : "Tetiklenenleri Temizle"}
            </button>
          )}
        </div>
        {alertActionError && <p className="order-error">{alertActionError}</p>}
        <div className="market-table-wrapper">
          <table className="market-table">
            <thead>
              <tr>
                <th>Coin</th>
                <th>{en ? "Condition" : "Koşul"}</th>
                <th>{en ? "Target Price (USDT)" : "Hedef Fiyat (USDT)"}</th>
                <th>{en ? "Status" : "Durum"}</th>
                <th>{en ? "Action" : "İşlem"}</th>
              </tr>
            </thead>
            <tbody>
              {[...activeAlerts, ...triggeredAlerts].map((a) => (
                <tr key={a.id}>
                  <td>
                    <div className="market-coin-cell">
                      <CoinIcon symbol={a.symbol} size={22} />
                      <strong>{formatPair(a.symbol)}</strong>
                    </div>
                  </td>
                  <td>
                    {a.direction === "ABOVE"
                      ? en
                        ? "Rises above"
                        : "Üstüne çıkınca"
                      : en
                        ? "Drops below"
                        : "Altına inince"}
                  </td>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>
                    {formatMoney(a.price, digitsOf(a.symbol))}
                  </td>
                  <td>
                    {a.status === "ACTIVE" ? (
                      <span className="price-up">{en ? "Active" : "Aktif"}</span>
                    ) : (
                      <span className="alert-triggered-badge">
                        {en
                          ? `Triggered${a.triggered_price ? ` (${formatMoney(a.triggered_price, digitsOf(a.symbol))})` : ""}`
                          : `Tetiklendi${a.triggered_price ? ` (${formatMoney(a.triggered_price, digitsOf(a.symbol))})` : ""}`}
                      </span>
                    )}
                  </td>
                  <td>
                    {a.status === "ACTIVE" ? (
                      <button
                        type="button"
                        className="btn-danger-sm"
                        disabled={cancellingAlertId === a.id}
                        onClick={() => handleCancelAlert(a.id)}
                      >
                        {cancellingAlertId === a.id
                          ? en
                            ? "Cancelling..."
                            : "İptal ediliyor..."
                          : en
                            ? "Cancel"
                            : "İptal"}
                      </button>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
              {activeAlerts.length === 0 && triggeredAlerts.length === 0 && (
                <tr>
                  <td colSpan={5} className="table-empty-cell">
                    {alertsLoadError
                      ? en
                        ? "Failed to load price alerts."
                        : "Fiyat alarmları yüklenemedi."
                      : en
                        ? "No price alerts yet. Click the bell icon on any coin row to add one."
                        : "Henüz fiyat alarmınız yok. Alarm kurmak için coin satırındaki zil butonuna tıklayın."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {alertModalSymbol && (
        <AlertModal
          key={alertModalSymbol}
          symbol={alertModalSymbol}
          currentBid={alertModalCoin?.bid ?? null}
          onClose={() => setAlertModalSymbol(null)}
          onCreated={(created) =>
            setAlerts((prev) => [created, ...prev.filter((a) => a.id !== created.id)])
          }
        />
      )}
    </section>
  );
}