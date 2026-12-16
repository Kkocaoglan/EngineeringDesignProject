/** Bilinen 12 kripto para için görünen adlar (bilinmeyen sembolde kodun kendisi gösterilir). */
export const COIN_NAMES: Record<string, string> = {
  BTCUSDT: "Bitcoin",
  ETHUSDT: "Ethereum",
  BNBUSDT: "BNB",
  XRPUSDT: "XRP",
  SOLUSDT: "Solana",
  DOGEUSDT: "Dogecoin",
  TRXUSDT: "TRON",
  ADAUSDT: "Cardano",
  LINKUSDT: "Chainlink",
  LTCUSDT: "Litecoin",
  AVAXUSDT: "Avalanche",
  NEARUSDT: "NEAR Protocol",
};

/** Sembolün görünen adını döner; eşlemede yoksa ekranı bozmadan sembol kodunu döner. */
export function getCoinName(symbol: string): string {
  return COIN_NAMES[symbol] ?? symbol;
}

/** `BTCUSDT` -> `BTC/USDT`; USDT ile bitmeyen veya bilinmeyen sembolü bozmadan döner. */
export function formatPair(symbol: string): string {
  if (symbol.endsWith("USDT") && symbol.length > 4) {
    return `${symbol.slice(0, -4)}/USDT`;
  }
  return symbol;
}

/** `DOGEUSDT` -> `DOGE`; USDT ile bitmeyen sembolde kodun kendisini döner. */
export function getBaseAsset(symbol: string): string {
  if (symbol.endsWith("USDT") && symbol.length > 4) {
    return symbol.slice(0, -4);
  }
  return symbol;
}

/** Piyasa tablosunu sembol kodu, çift adı veya coin adına göre filtreler. */
export function filterCoinsByQuery<T extends { symbol: string }>(coins: T[], query: string): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return coins;
  return coins.filter((c) => {
    const sym = c.symbol.toLowerCase();
    const pair = formatPair(c.symbol).toLowerCase();
    const name = getCoinName(c.symbol).toLowerCase();
    return sym.includes(q) || pair.includes(q) || name.includes(q);
  });
}
