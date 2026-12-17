import Decimal from "decimal.js";
import { formatMoney, formatQty, normalizeDecimalInput } from "./format";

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

/**
 * Mum grafiği fiyat ekseni biçimi (#178):
 * Sembolün basamak sayısına göre `precision` ve `minMove` üretir (bilinmeyen sembolde 2 ondalık yedek).
 */
export function candlePriceFormat(symbol: string): {
  type: "price";
  precision: number;
  minMove: number;
} {
  const precision = digitsOf(symbol);
  const minMove = Number(new Decimal(10).pow(-precision).toFixed(precision));
  return { type: "price", precision, minMove };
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

/** Backend `money.q8` ile uyumlu: 8 ondalık, ROUND_HALF_EVEN (bankacı yuvarlaması). */
export function q8(value: Decimal): Decimal {
  return value.toDecimalPlaces(8, Decimal.ROUND_HALF_EVEN);
}

/** Backend `money.mul` ile uyumlu: a × b, 8 ondalığa yuvarlanmış. */
export function mul8(a: Decimal, b: Decimal): Decimal {
  return q8(a.mul(b));
}

export function floorToStep(v: Decimal, step: Decimal): Decimal {
  return v.div(step).floor().mul(step);
}

/**
 * Backend `money.quantity_for_quote` ile birebir uyumlu:
 * `mul8(q, price) + mul8(notional, feeRate) <= quoteAmount` olacak en büyük step-katı miktarı döner.
 */
export function quantityForQuote(
  quoteAmount: Decimal,
  price: Decimal,
  feeRate: Decimal,
  step: Decimal
): Decimal {
  if (quoteAmount.lte(0) || price.lte(0) || step.lte(0) || feeRate.lt(0)) {
    return new Decimal(0);
  }
  const raw = quoteAmount.div(price.mul(feeRate.plus(1)));
  let q = q8(floorToStep(raw, step));
  while (q.gt(0)) {
    const notional = mul8(q, price);
    const fee = mul8(notional, feeRate);
    if (notional.plus(fee).lte(quoteAmount)) {
      break;
    }
    q = q8(q.minus(step));
  }
  return q.gt(0) ? q : new Decimal(0);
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
  const normalizedQty = normalizeDecimalInput(quantity);
  if (!/^\d+(\.\d+)?$/.test(normalizedQty)) return null;
  try {
    const p = new Decimal(normalizeDecimalInput(price));
    const rawQty = new Decimal(normalizedQty);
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

/**
 * Tutar (USDT) ile MARKET BUY önizlemesi (#161).
 * Gerçekleşen toplam (`notional + fee`) girilen `quoteAmount` değerini asla aşmaz.
 */
export function calcQuoteAmountPreview(
  price: string,
  quoteAmountRaw: string,
  rules: ExchangeRules,
  cash: string | null
): OrderPreview | null {
  if (!rules.stepSize || !rules.feeRate) return null;
  const trimmed = normalizeDecimalInput(quoteAmountRaw);
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null;
  const [intPart, fracPart = ""] = trimmed.split(".");
  if (intPart.replace(/^0+/, "").length > 12 || fracPart.length > 8) return null;
  try {
    const p = new Decimal(normalizeDecimalInput(price));
    const quoteAmount = new Decimal(trimmed);
    const step = new Decimal(rules.stepSize);
    const rate = new Decimal(rules.feeRate);
    const minQty = rules.minQty ? new Decimal(rules.minQty) : null;
    const minNotional = rules.minNotional ? new Decimal(rules.minNotional) : null;
    if (
      !p.isFinite() ||
      !quoteAmount.isFinite() ||
      !step.isFinite() ||
      !rate.isFinite() ||
      p.lte(0) ||
      quoteAmount.lte(0) ||
      step.lte(0) ||
      rate.lt(0) ||
      (minQty !== null && (!minQty.isFinite() || minQty.lt(0))) ||
      (minNotional !== null && (!minNotional.isFinite() || minNotional.lt(0)))
    ) {
      return null;
    }

    const qty = quantityForQuote(quoteAmount, p, rate, step);
    const notional = mul8(qty, p);
    const fee = mul8(notional, rate);
    const total = notional.plus(fee);

    let remaining: Decimal | null = null;
    let maxQty: Decimal | null = null;
    let insufficient = false;
    if (cash !== null) {
      const balance = new Decimal(cash);
      remaining = balance.minus(total);
      maxQty = quantityForQuote(balance, p, rate, step);
      insufficient = quoteAmount.gt(balance) || total.gt(balance);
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
      rounded: false,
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

export type PercentCalcInput = {
  mode: "QUANTITY" | "QUOTE_AMOUNT";
  side: "BUY" | "SELL";
  percent: 25 | 50 | 75 | 100;
  price: string | null;
  stepSize: string | null | undefined;
  feeRate: string | null | undefined;
  cash: string | null;
  availablePosition: string | null;
};

/** %25 / %50 / %75 / %100 butonları için üst sınırı aşmayan kesin girdi değeri üretir (#161). */
export function calcPercentInputValue(input: PercentCalcInput): string | null {
  try {
    const ratio = new Decimal(input.percent).div(100);
    if (input.mode === "QUOTE_AMOUNT") {
      if (input.side !== "BUY" || input.cash === null) return null;
      const balance = new Decimal(input.cash);
      if (!balance.isFinite() || balance.lte(0)) return null;
      const amt = balance.mul(ratio).toDecimalPlaces(2, Decimal.ROUND_DOWN);
      return amt.gt(0) ? amt.toFixed(2) : null;
    }

    if (!input.stepSize) return null;
    const step = new Decimal(input.stepSize);
    if (!step.isFinite() || step.lte(0)) return null;

    if (input.side === "BUY") {
      if (input.cash === null || input.price === null || !input.feeRate) return null;
      const balance = new Decimal(input.cash);
      const p = new Decimal(input.price);
      const rate = new Decimal(input.feeRate);
      if (!balance.isFinite() || balance.lte(0) || !p.isFinite() || p.lte(0)) return null;
      const budget = balance.mul(ratio);
      const qty = quantityForQuote(budget, p, rate, step);
      return qty.gt(0) ? qty.toFixed(step.decimalPlaces()) : null;
    }

    if (input.availablePosition === null) return null;
    const pos = new Decimal(input.availablePosition);
    if (!pos.isFinite() || pos.lte(0)) return null;
    const qty = floorToStep(pos.mul(ratio), step);
    return qty.gt(0) ? qty.toFixed(step.decimalPlaces()) : null;
  } catch {
    return null;
  }
}

export type OrderPayloadInput = {
  symbol: string;
  side: "BUY" | "SELL";
  type: OrderType;
  quantity?: string | null;
  quoteAmount?: string | null;
  expectedPrice?: string | null;
  limitPrice?: string | null;
  stopPrice?: string | null;
};

/**
 * Sözleşme (#122, #159) uyumlu POST /orders gövdesini oluşturur.
 * MARKET BUY + quoteAmount durumunda `quantity` gönderilmez, `quote_amount` gönderilir.
 */
export function buildOrderPayload(input: OrderPayloadInput): Record<string, string> {
  if (input.type === "LIMIT") {
    return {
      symbol: input.symbol,
      side: input.side,
      type: "LIMIT",
      quantity: input.quantity ?? "",
      limit_price: input.limitPrice ?? "",
    };
  }
  if (input.type === "STOP") {
    return {
      symbol: input.symbol,
      side: "SELL",
      type: "STOP",
      quantity: input.quantity ?? "",
      stop_price: input.stopPrice ?? "",
    };
  }
  if (input.side === "BUY" && input.quoteAmount) {
    return {
      symbol: input.symbol,
      side: "BUY",
      quote_amount: input.quoteAmount,
      expected_price: input.expectedPrice ?? "",
    };
  }
  return {
    symbol: input.symbol,
    side: input.side,
    quantity: input.quantity ?? "",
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
