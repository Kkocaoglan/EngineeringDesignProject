import Decimal from "decimal.js";
import { formatMoney, formatQty } from "./format";

// Fiyatın ekranda kaç basamakla gösterileceği (Binance tickSize ile uyumlu; varsayılan 2)
export const PRICE_DIGITS: Record<string, number> = {
  XRPUSDT: 4,
  DOGEUSDT: 5,
  TRXUSDT: 4,
  ADAUSDT: 4,
  LINKUSDT: 3,
  AVAXUSDT: 3,
  NEARUSDT: 3,
};

export function digitsOf(symbol: string): number {
  return PRICE_DIGITS[symbol] ?? 2;
}

export const ORDER_ERROR_MESSAGES: Record<string, string> = {
  INSUFFICIENT_FUNDS: "Yetersiz bakiye.",
  INSUFFICIENT_POSITION: "Elinde bu kadar coin yok.",
  FILTER_VIOLATION: "Miktar veya tutar borsa kurallarına uymuyor.",
  DEPTH_EXCEEDED: "Bu fiyattan bu kadar miktar işlenemiyor, daha az dene.",
  QUOTE_STALE: "Canlı fiyat alınamıyor, emirler geçici olarak kapalı.",
  PRICE_MOVED: "Fiyat değişti. Önizlemeyi kontrol edip tekrar dene.",
  IDEMPOTENCY_KEY_REUSED: "Bu emir zaten gönderildi.",
  NOT_AUTHENTICATED: "Emir vermek için giriş yapmalısın.",
  TOO_MANY_REQUESTS: "Çok hızlı emir veriyorsun, biraz bekle.",
  TOO_MANY_OPEN_ORDERS: "En fazla 20 açık emir oluşturabilirsin.",
  TOO_MANY_ALERTS: "En fazla 20 aktif fiyat alarmı kurabilirsin.",
  ORDER_NOT_OPEN: "Bu emir artık açık değil, iptal edilemez.",
  ORDER_NOT_FOUND: "Emir bulunamadı.",
  ALERT_NOT_FOUND: "Fiyat alarmı bulunamadı.",
  VALIDATION_ERROR: "Girilen değer geçersiz.",
};

export function getOrderErrorMessage(
  code: string,
  serverMessage?: string | null,
  side?: "BUY" | "SELL"
): string {
  if (typeof serverMessage === "string" && serverMessage.trim() !== "") {
    return serverMessage.trim();
  }
  if (code === "DEPTH_EXCEEDED" && side === "SELL") {
    return "Bu fiyattan bu kadar miktar satılamıyor, daha az dene.";
  }
  if (code === "DEPTH_EXCEEDED" && side === "BUY") {
    return "Bu fiyattan bu kadar miktar alınamıyor, daha az dene.";
  }
  return ORDER_ERROR_MESSAGES[code] ?? "Emir reddedildi.";
}

export function floorToStep(v: Decimal, step: Decimal): Decimal {
  return v.div(step).floor().mul(step);
}

export type OrderType = "MARKET" | "LIMIT" | "STOP";

export type ExchangeRules = {
  stepSize?: string | null;
  minQty?: string | null;
  minNotional?: string | null;
  feeRate?: string | null;
};

export type OrderPreview = {
  qty: Decimal;
  notional: Decimal;
  tooSmall: boolean;
  belowMinQty: boolean;
  belowMinNotional: boolean;
  minQty: Decimal | null;
  minNotional: Decimal | null;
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
  rules: ExchangeRules,
  cash: string | null,
  availablePosition: string | null = null
): OrderPreview | null {
  if (!rules.stepSize || !rules.feeRate) return null;
  try {
    const p = new Decimal(price);
    const rawQty = new Decimal(quantity);
    const step = new Decimal(rules.stepSize);
    const rate = new Decimal(rules.feeRate);
    const minQty = rules.minQty ? new Decimal(rules.minQty) : null;
    const minNotional = rules.minNotional ? new Decimal(rules.minNotional) : null;
    if (
      !p.isFinite() ||
      !rawQty.isFinite() ||
      !step.isFinite() ||
      !rate.isFinite() ||
      p.lte(0) ||
      rawQty.lte(0) ||
      step.lte(0) ||
      rate.lt(0) ||
      (minQty !== null && (!minQty.isFinite() || minQty.lt(0))) ||
      (minNotional !== null && (!minNotional.isFinite() || minNotional.lt(0)))
    ) {
      return null;
    }

    const qty = floorToStep(rawQty, step);
    const notional = p.mul(qty);
    const fee = notional.mul(rate);
    const total = side === "BUY" ? notional.plus(fee) : notional.minus(fee);

    // Bakiye kontrolü: alışta USDT nakit, satışta kullanılabilir coin miktarı (#160)
    let remaining: Decimal | null = null;
    let maxQty: Decimal | null = null;
    let insufficient = false;
    if (side === "BUY" && cash !== null) {
      const balance = new Decimal(cash);
      remaining = balance.minus(total);
      maxQty = floorToStep(balance.div(p.mul(rate.plus(1))), step);
      insufficient = total.gt(balance);
    } else if (side === "SELL" && availablePosition !== null) {
      const pos = new Decimal(availablePosition);
      if (pos.isFinite() && pos.gte(0)) {
        maxQty = floorToStep(pos, step);
        insufficient = qty.gt(pos);
      }
    }

    const tooSmall = qty.lte(0);
    const belowMinQty = !tooSmall && minQty !== null && qty.lt(minQty);
    const belowMinNotional = !tooSmall && minNotional !== null && notional.lt(minNotional);

    return {
      qty,
      notional,
      tooSmall,
      belowMinQty,
      belowMinNotional,
      minQty,
      minNotional,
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

export type OrderPayloadInput = {
  symbol: string;
  side: "BUY" | "SELL";
  type: OrderType;
  quantity: string;
  expectedPrice?: string | null;
  limitPrice?: string | null;
  stopPrice?: string | null;
};

/**
 * Sözleşme (#122) uyumlu POST /orders gövdesini oluşturur.
 * MARKET emirlerinde type göndermeden mevcut davranış korunur.
 */
export function buildOrderPayload(input: OrderPayloadInput): Record<string, string> {
  if (input.type === "LIMIT") {
    return {
      symbol: input.symbol,
      side: input.side,
      type: "LIMIT",
      quantity: input.quantity,
      limit_price: input.limitPrice ?? "",
    };
  }
  if (input.type === "STOP") {
    return {
      symbol: input.symbol,
      side: "SELL",
      type: "STOP",
      quantity: input.quantity,
      stop_price: input.stopPrice ?? "",
    };
  }
  return {
    symbol: input.symbol,
    side: input.side,
    quantity: input.quantity,
    expected_price: input.expectedPrice ?? "",
  };
}

export type OrderOk = {
  order_id?: string;
  status?: "OPEN" | "FILLED" | "CANCELLED" | "REJECTED";
  type?: OrderType;
  side?: "BUY" | "SELL";
  symbol: string;
  quantity: string;
  fill_price?: string;
  limit_price?: string | null;
  stop_price?: string | null;
  fee?: string;
  cash_after?: string;
  created_at?: string;
};

export function formatOrderSuccess(d: OrderOk): string {
  try {
    const priceDigits = digitsOf(d.symbol);
    if (d.status === "OPEN") {
      const label = d.type === "STOP" ? "Stop-zarar emri" : "Limit emri";
      const targetPrice = d.type === "STOP" ? d.stop_price : d.limit_price;
      const priceText = targetPrice ? ` @ ${formatMoney(targetPrice, priceDigits)} USDT` : "";
      return `${label} oluşturuldu: ${formatQty(d.quantity)} ${d.symbol}${priceText}`;
    }
    return `Emir gerçekleşti: ${formatQty(d.quantity)} ${d.symbol} @ ${formatMoney(d.fill_price ?? "0", priceDigits)} USDT · komisyon ${formatQty(d.fee ?? "0")} USDT · kalan bakiye ${formatMoney(d.cash_after ?? "0", 2)} USDT`;
  } catch {
    return d.status === "OPEN" ? "Açık emir oluşturuldu." : "Emir gerçekleşti.";
  }
}
