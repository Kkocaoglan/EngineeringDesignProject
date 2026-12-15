export type MarketRow = {
  symbol: string;
  bid: string | null;
  ask: string | null;
  spread: string | null;
  received_at: string | null;
  tradeable: boolean;
};

export type CoinRow = MarketRow & { dir: "up" | "down" | null; tick: number };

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
        return existing;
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
