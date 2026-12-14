import Decimal from "decimal.js";

export const COMMISSION_RATE = "0.001"; // yüzde 0,1 (sözleşme örneğiyle uyumlu)

export const STEP_SIZES: Record<string, string> = {
  BTCUSDT: "0.00001",
  ETHUSDT: "0.0001",
  BNBUSDT: "0.001",
  SOLUSDT: "0.001",
  XRPUSDT: "0.1",
};

// Fiyatın ekranda kaç basamakla gösterileceği (varsayılan 2)
export const PRICE_DIGITS: Record<string, number> = { XRPUSDT: 4 };

export function digitsOf(symbol: string): number {
  return PRICE_DIGITS[symbol] ?? 2;
}

export const ORDER_ERROR_MESSAGES: Record<string, string> = {
  INSUFFICIENT_FUNDS: "Yetersiz bakiye.",
  INSUFFICIENT_POSITION: "Elinde bu kadar coin yok.",
  FILTER_VIOLATION: "Miktar veya tutar borsa kurallarına uymuyor.",
  DEPTH_EXCEEDED: "Bu fiyattan bu kadar miktar alınamıyor, daha az dene.",
  QUOTE_STALE: "Canlı fiyat alınamıyor, emirler geçici olarak kapalı.",
  PRICE_MOVED: "Fiyat değişti. Önizlemeyi kontrol edip tekrar dene.",
  IDEMPOTENCY_KEY_REUSED: "Bu emir zaten gönderildi.",
  NOT_AUTHENTICATED: "Emir vermek için giriş yapmalısın.",
  TOO_MANY_REQUESTS: "Çok hızlı emir veriyorsun, biraz bekle.",
};

export function getOrderErrorMessage(code: string): string {
  return ORDER_ERROR_MESSAGES[code] ?? "Emir reddedildi.";
}

export function floorToStep(v: Decimal, step: Decimal): Decimal {
  return v.div(step).floor().mul(step);
}

export type OrderPreview = {
  qty: Decimal;
  tooSmall: boolean;
  rounded: boolean;
  fee: Decimal;
  total: Decimal;
  remaining: Decimal | null;
  maxQty: Decimal | null;
  insufficient: boolean;
  dec: number;
};

export function calcPreview(
  side: "BUY" | "SELL",
  price: string,
  quantity: string,
  stepSize: string,
  cash: string | null,
  commissionRate: string = COMMISSION_RATE
): OrderPreview | null {
  try {
    const p = new Decimal(price);
    const rawQty = new Decimal(quantity);
    const step = new Decimal(stepSize);
    const rate = new Decimal(commissionRate);
    if (p.lte(0) || rawQty.lte(0) || step.lte(0) || rate.lt(0)) return null;

    const qty = floorToStep(rawQty, step);
    const notional = p.mul(qty);
    const fee = notional.mul(rate);
    const total = side === "BUY" ? notional.plus(fee) : notional.minus(fee);

    // Bakiye kontrolü sadece alışta (satışta backend kontrol ediyor)
    let remaining: Decimal | null = null;
    let maxQty: Decimal | null = null;
    let insufficient = false;
    if (side === "BUY" && cash !== null) {
      const balance = new Decimal(cash);
      remaining = balance.minus(total);
      maxQty = floorToStep(balance.div(p.mul(rate.plus(1))), step);
      insufficient = total.gt(balance);
    }

    return {
      qty,
      tooSmall: qty.lte(0),
      rounded: !qty.eq(rawQty),
      fee,
      total,
      remaining,
      maxQty,
      insufficient,
      dec: step.decimalPlaces(),
    };
  } catch {
    return null;
  }
}

export type OrderOk = {
  symbol: string;
  quantity: string;
  fill_price: string;
  fee: string;
  cash_after: string;
};

export function formatOrderSuccess(d: OrderOk): string {
  try {
    return `Emir gerçekleşti: ${new Decimal(d.quantity).toFixed()} ${d.symbol} @ ${new Decimal(d.fill_price).toFixed(2)} USDT · komisyon ${new Decimal(d.fee).toFixed()} USDT · kalan bakiye ${new Decimal(d.cash_after).toFixed(2)} USDT`;
  } catch {
    return "Emir gerçekleşti.";
  }
}
