import { useEffect, useState } from "react";
import { ApiError as ClientApiError, api, type OpenOrder, type TransferItem } from "../api/client";
import { CoinIcon } from "../components/CoinIcon";
import { useLanguage } from "../context/languageContextDef";
import { calcTradeTotal, formatMoney, formatQty } from "../utils/format";
import { digitsOf, getOrderErrorMessage } from "../utils/orderPreview";
import { formatPair } from "../utils/symbols";

const API_BASE = "/api";
const PAGE_LIMIT = 50;

type Trade = {
  id: string;
  order_id: string;
  symbol: string;
  side: "BUY" | "SELL";
  quantity: string;
  price: string;
  notional: string;
  fee: string;
  created_at: string;
};

type TradesPage = { items: Trade[]; next_cursor: string | null };

// docs/api.md → GET /trades hata kodları (#185 TR/EN uyumlu)
function formatHistoryError(code: string, fallback: "TRADES" | "TRANSFERS", en: boolean): string {
  if (!code) return "";
  if (code === "NETWORK") {
    return en ? "Could not reach the server." : "Sunucuya ulaşılamadı.";
  }
  if (code === "BAD_CURSOR") {
    return en
      ? "Invalid pagination cursor. Refresh the list and try again."
      : "Sayfalama bilgisi geçersiz. Listeyi yenileyip tekrar dene.";
  }
  if (code === "NOT_AUTHENTICATED") {
    return en
      ? "Your session has expired. Please log in again."
      : "Oturumun kapanmış. Lütfen tekrar giriş yap.";
  }
  if (fallback === "TRANSFERS") {
    return en ? "Could not load cash transfers." : "Para hareketleri alınamadı.";
  }
  return en ? "Failed to load trade history." : "İşlem geçmişi alınamadı.";
}

class ApiError extends Error {
  code: string;
  constructor(code: string) {
    super(code);
    this.code = code;
  }
}

function extractCode(data: any): string {
  const c =
    data?.code ??
    data?.error?.code ??
    data?.detail?.code ??
    (typeof data?.detail === "string" ? data.detail : undefined) ??
    (typeof data?.error === "string" ? data.error : undefined);
  return typeof c === "string" ? c : "UNKNOWN";
}

async function fetchTrades(cursor: string | null): Promise<TradesPage> {
  const params = new URLSearchParams({ limit: String(PAGE_LIMIT) });
  if (cursor) params.set("cursor", cursor);

  let res: Response;
  try {
    res = await fetch(`${API_BASE}/trades?${params}`, {
      credentials: "include", // oturum çerezi için
    });
  } catch {
    throw new ApiError("NETWORK");
  }
  const data = await res.json().catch(() => null);

  if (!res.ok) {
    const code = extractCode(data);
    throw new ApiError(res.status === 401 ? "NOT_AUTHENTICATED" : code);
  }
  return data as TradesPage;
}

// Tarih: Türkiye saati
function formatDate(iso: string) {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  const d = new Date(hasZone ? iso : iso + "Z");
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString("tr-TR", {
    timeZone: "Europe/Istanbul",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

// Alışta tutar + komisyon, satışta tutar - komisyon (emir önizlemesiyle aynı mantık)
function totalOf(t: Trade) {
  return calcTradeTotal(t.side, t.notional, t.fee);
}

function safe(fn: () => string, fallback: string) {
  try {
    return fn();
  } catch {
    return fallback;
  }
}

export default function TradeHistory() {
  const { lang } = useLanguage();
  const en = lang === "en";
  const [activeTab, setActiveTab] = useState<"TRADES" | "ORDERS" | "TRANSFERS">("TRADES");
  const [trades, setTrades] = useState<Trade[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [orders, setOrders] = useState<OpenOrder[]>([]);
  const [orderFilter, setOrderFilter] = useState<"ALL" | "CANCELLED" | "REJECTED">("ALL");
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [ordersError, setOrdersError] = useState("");
  const [transfers, setTransfers] = useState<TransferItem[]>([]);
  const [transfersLoading, setTransfersLoading] = useState(false);
  const [transfersError, setTransfersError] = useState("");

  async function load(cursor: string | null) {
    setLoading(true);
    setError("");
    try {
      const page = await fetchTrades(cursor);
      setTrades((prev) => {
        if (cursor === null) return page.items; // ilk yükleme / yenileme
        const seen = new Set(prev.map((t) => t.id));
        return [...prev, ...page.items.filter((t) => !seen.has(t.id))];
      });
      setNextCursor(page.next_cursor ?? null);
    } catch (e) {
      setError(e instanceof ApiError ? e.code : "NETWORK");
    } finally {
      setLoading(false);
    }
  }

  async function loadOrders() {
    setOrdersLoading(true);
    setOrdersError("");
    try {
      const [cancelled, rejected] = await Promise.all([
        api.listOrders("CANCELLED"),
        api.listOrders("REJECTED"),
      ]);
      const combined = [
        ...(Array.isArray(cancelled) ? cancelled : []),
        ...(Array.isArray(rejected) ? rejected : []),
      ].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
      setOrders(combined);
    } catch (e) {
      setOrdersError(
        e instanceof ClientApiError
          ? e.message
          : en
            ? "Could not load order history."
            : "Emir geçmişi alınamadı."
      );
    } finally {
      setOrdersLoading(false);
    }
  }

  async function loadTransfers() {
    setTransfersLoading(true);
    setTransfersError("");
    try {
      const items = await api.transfers();
      setTransfers(Array.isArray(items) ? items : []);
    } catch (e) {
      setTransfersError(
        e instanceof ClientApiError
          ? e.code === "NETWORK_ERROR"
            ? "NETWORK"
            : e.code
          : "TRANSFERS_FAILED"
      );
    } finally {
      setTransfersLoading(false);
    }
  }

  useEffect(() => {
    load(null);
  }, []);

  const switchTab = (tab: "TRADES" | "ORDERS" | "TRANSFERS") => {
    setActiveTab(tab);
    if (tab === "ORDERS") {
      loadOrders();
    } else if (tab === "TRANSFERS") {
      loadTransfers();
    }
  };

  const visibleOrders =
    orderFilter === "ALL" ? orders : orders.filter((o) => o.status === orderFilter);

  return (
    <section className="market-page">
      <div className="market-heading">
        <h1>{en ? "Trade History" : "Geçmiş"}</h1>
        <p>
          {activeTab === "TRADES"
            ? en
              ? "Your executed trades (newest to oldest, Turkey time)."
              : "Gerçekleşen işlemlerin (en yeniden eskiye, Türkiye saati)."
            : activeTab === "ORDERS"
              ? en
                ? "Your cancelled and rejected orders (newest to oldest)."
                : "İptal edilen ve reddedilen emirlerin (en yeniden eskiye)."
              : en
                ? "Your simulated deposits and withdrawals (newest to oldest)."
                : "Sanal para yatırma ve çekme hareketlerin (en yeniden eskiye)."}
        </p>
      </div>

      <div className="sub-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "TRADES"}
          className={`sub-tab-btn ${activeTab === "TRADES" ? "active" : ""}`}
          onClick={() => switchTab("TRADES")}
        >
          {en ? "Trades" : "İşlemler"}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "ORDERS"}
          data-testid="orders-history-tab"
          className={`sub-tab-btn ${activeTab === "ORDERS" ? "active" : ""}`}
          onClick={() => switchTab("ORDERS")}
        >
          {en ? "Order History" : "Emir Geçmişi"}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "TRANSFERS"}
          className={`sub-tab-btn ${activeTab === "TRANSFERS" ? "active" : ""}`}
          onClick={() => switchTab("TRANSFERS")}
        >
          {en ? "Cash Transfers" : "Para hareketleri"}
        </button>
      </div>

      {activeTab === "TRADES" ? (
        <>
          {error && <p className="order-error">{formatHistoryError(error, "TRADES", en)}</p>}

          <div className="market-table-wrapper">
            <table className="market-table">
              <thead>
                <tr>
                  <th>{en ? "Date" : "Tarih"}</th>
                  <th>Coin</th>
                  <th>{en ? "Side" : "Yön"}</th>
                  <th className="num-col">{en ? "Quantity" : "Miktar"}</th>
                  <th className="num-col">{en ? "Price (USDT)" : "Fiyat (USDT)"}</th>
                  <th className="num-col">{en ? "Fee (USDT)" : "Komisyon (USDT)"}</th>
                  <th className="num-col">{en ? "Total (USDT)" : "Toplam (USDT)"}</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((t) => (
                  <tr key={t.id}>
                    <td>{formatDate(t.created_at)}</td>
                    <td>
                      <div className="market-coin-cell">
                        <CoinIcon symbol={t.symbol} size={22} />
                        <strong>{formatPair(t.symbol)}</strong>
                      </div>
                    </td>
                    <td>
                      <span className={`side-badge ${t.side === "BUY" ? "side-badge-buy" : "side-badge-sell"}`}>
                        {t.side === "BUY" ? (en ? "Buy" : "Alış") : en ? "Sell" : "Satış"}
                      </span>
                    </td>
                    <td className="num-col">{formatQty(t.quantity)}</td>
                    <td className="num-col">{formatMoney(t.price, digitsOf(t.symbol))}</td>
                    <td className="num-col">{formatMoney(t.fee, 4)}</td>
                    <td className="num-col">{safe(() => formatMoney(totalOf(t).toFixed(), 2), formatMoney(t.notional, 2))}</td>
                  </tr>
                ))}
                {!loading && !error && trades.length === 0 && (
                  <tr>
                    <td colSpan={7} className="table-empty-cell">{en ? "No trades yet." : "Henüz işlem yok."}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: 16, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            {nextCursor && (
              <button
                type="button"
                className="btn-secondary"
                onClick={() => load(nextCursor)}
                disabled={loading}
              >
                {loading ? (en ? "Loading..." : "Yükleniyor...") : en ? "Load More" : "Daha fazla yükle"}
              </button>
            )}
            <button
              type="button"
              className="btn-secondary"
              onClick={() => load(null)}
              disabled={loading}
            >
              {en ? "Refresh" : "Yenile"}
            </button>
            {loading && trades.length === 0 && (
              <span className="text-muted-sm"> {en ? "Loading..." : "Yükleniyor..."}</span>
            )}
          </div>
        </>
      ) : activeTab === "ORDERS" ? (
        <>
          <div className="chart-range-group" style={{ marginBottom: 14 }} role="group" aria-label={en ? "Filter order status" : "Emir durumu filtresi"}>
            {(["ALL", "CANCELLED", "REJECTED"] as const).map((st) => (
              <button
                key={st}
                type="button"
                className={`chart-range-btn${orderFilter === st ? " active" : ""}`}
                aria-pressed={orderFilter === st}
                onClick={() => setOrderFilter(st)}
              >
                {st === "ALL"
                  ? en
                    ? "All"
                    : "Tümü"
                  : st === "CANCELLED"
                    ? en
                      ? "Cancelled"
                      : "İptal Edilen"
                    : en
                      ? "Rejected"
                      : "Reddedilen"}
              </button>
            ))}
          </div>

          {ordersError && <p className="order-error">{ordersError}</p>}

          <div className="market-table-wrapper" data-testid="order-history-table">
            <table className="market-table">
              <thead>
                <tr>
                  <th>{en ? "Date" : "Tarih"}</th>
                  <th>Coin</th>
                  <th>{en ? "Type" : "Tür"}</th>
                  <th>{en ? "Side" : "Yön"}</th>
                  <th className="num-col">{en ? "Quantity" : "Miktar"}</th>
                  <th className="num-col">{en ? "Target Price (USDT)" : "Hedef Fiyat (USDT)"}</th>
                  <th>{en ? "Status" : "Durum"}</th>
                </tr>
              </thead>
              <tbody>
                {visibleOrders.map((o) => {
                  const targetPrice = o.type === "STOP" ? o.stop_price : o.limit_price;
                  const reasonText = o.reject_reason
                    ? getOrderErrorMessage(o.reject_reason, null, o.side)
                    : null;
                  return (
                    <tr key={o.order_id}>
                      <td>{formatDate(o.created_at)}</td>
                      <td>
                        <div className="market-coin-cell">
                          <CoinIcon symbol={o.symbol} size={22} />
                          <strong>{formatPair(o.symbol)}</strong>
                        </div>
                      </td>
                      <td>
                        {o.type === "STOP"
                          ? en
                            ? "Stop-loss"
                            : "Stop-zarar"
                          : o.type === "LIMIT"
                            ? "Limit"
                            : en
                              ? "Market"
                              : "Piyasa"}
                      </td>
                      <td>
                        <span className={`side-badge ${o.side === "BUY" ? "side-badge-buy" : "side-badge-sell"}`}>
                          {o.side === "BUY" ? (en ? "Buy" : "Alış") : en ? "Sell" : "Satış"}
                        </span>
                      </td>
                      <td className="num-col">{formatQty(o.quantity)}</td>
                      <td className="num-col">
                        {targetPrice ? formatMoney(targetPrice, digitsOf(o.symbol)) : "—"}
                      </td>
                      <td>
                        <span
                          className={`order-status-badge ${o.status === "REJECTED" ? "is-rejected" : "is-cancelled"}`}
                        >
                          {o.status === "REJECTED"
                            ? en
                              ? "Rejected"
                              : "Reddedildi"
                            : en
                              ? "Cancelled"
                              : "İptal edildi"}
                        </span>
                        {reasonText && (
                          <span className="order-reject-reason"> ({reasonText})</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {!ordersLoading && !ordersError && visibleOrders.length === 0 && (
                  <tr>
                    <td colSpan={7} className="table-empty-cell">
                      {en
                        ? "No cancelled or rejected orders yet."
                        : "Henüz iptal edilen veya reddedilen emir yok."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: 16, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={loadOrders}
              disabled={ordersLoading}
            >
              {en ? "Refresh" : "Yenile"}
            </button>
            {ordersLoading && orders.length === 0 && (
              <span className="text-muted-sm">{en ? "Loading..." : "Yükleniyor..."}</span>
            )}
          </div>
        </>
      ) : (
        <>
          {transfersError && (
            <p className="order-error">{formatHistoryError(transfersError, "TRANSFERS", en)}</p>
          )}

          <div className="market-table-wrapper">
            <table className="market-table">
              <thead>
                <tr>
                  <th>{en ? "Date" : "Tarih"}</th>
                  <th>{en ? "Type" : "Tür"}</th>
                  <th className="num-col">{en ? "Amount (USDT)" : "Tutar (USDT)"}</th>
                </tr>
              </thead>
              <tbody>
                {transfers.map((tr) => (
                  <tr key={tr.entry_id}>
                    <td>{formatDate(tr.created_at)}</td>
                    <td>
                      <span className={`side-badge ${tr.kind === "DEPOSIT" ? "side-badge-buy" : "side-badge-sell"}`}>
                        {tr.kind === "DEPOSIT"
                          ? en
                            ? "Deposit"
                            : "Yatırma"
                          : en
                            ? "Withdraw"
                            : "Çekme"}
                      </span>
                    </td>
                    <td className="num-col">{formatMoney(tr.amount)}</td>
                  </tr>
                ))}
                {!transfersLoading && !transfersError && transfers.length === 0 && (
                  <tr>
                    <td colSpan={3} className="table-empty-cell">
                      {en ? "No cash transfers yet." : "Henüz para hareketi yok."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: 16, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={loadTransfers}
              disabled={transfersLoading}
            >
              {en ? "Refresh" : "Yenile"}
            </button>
            {transfersLoading && transfers.length === 0 && (
              <span className="text-muted-sm">
                {en ? "Loading..." : "Yükleniyor..."}
              </span>
            )}
          </div>
        </>
      )}
    </section>
  );
}