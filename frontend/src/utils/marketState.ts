import Decimal from "decimal.js";

export type MarketRow = {
  symbol: string;
  bid: string | null;
  ask: string | null;
  spread: string | null;
  received_at: string | null;
  tradeable: boolean;
  step_size?: string | null;
  min_qty?: string | null;
  min_notional?: string | null;
  fee_rate?: string | null;
};

export type QuoteInput = {
  symbol: string;
  bid: string;
  ask: string;
  received_at: string;
};

export type CoinRow = MarketRow & { dir: "up" | "down" | null; tick: number };

/**
 * SSE `quote` olayını mevcut coin listesine uygular.
 * Backend bayat fiyatları da saniyede bir SSE `quote` ile yayınlayabildiği için
 * burada `tradeable: true` yazılmaz: mevcut satırın `tradeable` değeri korunur,
 * ilk kez SSE ile eklenen satır `tradeable: false` başlar (`isLive && hasMarketStatus` açar).
 */
export function applyQuoteUpdates(prev: CoinRow[], quotes: QuoteInput[]): CoinRow[] {
  if (quotes.length === 0) return prev;
  const quoteBySymbol = new Map(quotes.map((q) => [q.symbol, q]));
  const seen = new Set<string>();

  const updated = prev.map((c) => {
    const q = quoteBySymbol.get(c.symbol);
    if (!q) return c;
    seen.add(c.symbol);
    let { dir, tick } = c;
    if (c.bid !== null && !new Decimal(q.bid).eq(c.bid)) {
      dir = new Decimal(q.bid).gt(c.bid) ? "up" : "down";
      tick = c.tick + 1;
    }
    return {
      ...c,
      bid: q.bid,
      ask: q.ask,
      received_at: q.received_at,
      spread: new Decimal(q.ask).minus(q.bid).toFixed(),
      dir,
      tick,
    };
  });

  for (const q of quotes) {
    if (!seen.has(q.symbol)) {
      seen.add(q.symbol);
      updated.push({
        symbol: q.symbol,
        bid: q.bid,
        ask: q.ask,
        spread: new Decimal(q.ask).minus(q.bid).toFixed(),
        received_at: q.received_at,
        tradeable: false,
        dir: null,
        tick: 0,
      });
    }
  }

  return updated;
}

/**
 * `/api/markets` cevabını mevcut (SSE ile dolmuş olabilecek) coin listesiyle birleştirir.
 * Yalnızca mevcut SSE kaydı kesinlikle daha yeniyse (`existingTs > rowTs`) korunur;
 * eşit zaman damgasında backend'in `tradeable` bilgisi kazanır, yalnızca `dir`/`tick` taşınır.
 */
export function mergeMarketRows(rows: MarketRow[], prev: CoinRow[]): CoinRow[] {
  const prevBySymbol = new Map(prev.map((c) => [c.symbol, c]));
  const merged: CoinRow[] = rows.map((r) => {
    const existing = prevBySymbol.get(r.symbol);
    if (existing && existing.received_at !== null) {
      const existingTs = Date.parse(existing.received_at);
      const rowTs = r.received_at ? Date.parse(r.received_at) : -Infinity;
      if (!Number.isNaN(existingTs) && (Number.isNaN(rowTs) || existingTs > rowTs)) {
        return {
          ...existing,
          step_size: r.step_size ?? existing.step_size ?? null,
          min_qty: r.min_qty ?? existing.min_qty ?? null,
          min_notional: r.min_notional ?? existing.min_notional ?? null,
          fee_rate: r.fee_rate ?? existing.fee_rate ?? null,
        };
      }
    }
    return { ...r, dir: existing?.dir ?? null, tick: existing?.tick ?? 0 };
  });

  const mergedSymbols = new Set(merged.map((c) => c.symbol));
  for (const existing of prev) {
    if (!mergedSymbols.has(existing.symbol)) {
      merged.push(existing);
    }
  }
  return merged;
}

/**
 * Bir coin'in işleme kapalı olup olmadığını belirler.
 * `symbols_closed` listesine yalnızca canlı bağlantı ve sağlıklı `market_status` varken güvenilir;
 * aksi halde backend'in `coin.tradeable` değeri korunur.
 */
export function isCoinClosed(
  coin: Pick<CoinRow, "symbol" | "bid" | "ask" | "tradeable">,
  isLive: boolean,
  hasMarketStatus: boolean,
  symbolsClosed: string[]
): boolean {
  if (coin.bid === null || coin.ask === null) return true;
  if (symbolsClosed.includes(coin.symbol)) return true;
  if (isLive && hasMarketStatus) return false;
  return !coin.tradeable;
}
