import Decimal from "decimal.js";
import { STEP_SIZES } from "./orderPreview";

const MAX_TRANSFER_AMOUNT = new Decimal("1000000");

/** Para değerini binlik ayırıcı ve sabit ondalık basamakla biçimlendirir (decimal.js). */
export function formatMoney(s: string, digits = 2): string {
  try {
    const [int, frac] = new Decimal(s).toFixed(digits).split(".");
    const neg = int.startsWith("-");
    const body = (neg ? int.slice(1) : int).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return `${neg ? "-" : ""}${body}${frac ? "." + frac : ""}`;
  } catch {
    return s;
  }
}

/** Coin miktarını üstel gösterim ve gereksiz sıfır olmadan biçimlendirir. */
export function formatQty(s: string): string {
  try {
    return new Decimal(s).toFixed();
  } catch {
    return s;
  }
}

/** Piyasa fiyatını istenen ondalık basamakla gösterir; boşsa "—" döner. */
export function formatPrice(value: string | null, digits = 2): string {
  if (value === null) return "—";
  try {
    return new Decimal(value).toFixed(digits);
  } catch {
    return value;
  }
}

/** Sadece renk için işaret bakılır; K/Z hesaplanmaz. */
export function signClass(s: string): string {
  try {
    const d = new Decimal(s);
    if (d.gt(0)) return "price-up";
    if (d.lt(0)) return "price-down";
  } catch {
    /* geçersiz değer */
  }
  return "";
}

/** Satılamayan kırıntı: miktar > 0 ama borsa adımının (stepSize) altında. */
export function isDustPosition(symbol: string, quantity: string): boolean {
  const step = STEP_SIZES[symbol];
  if (!step) return false;
  try {
    const q = new Decimal(quantity);
    return q.gt(0) && q.lt(step);
  } catch {
    return false;
  }
}

/** İşlem toplamı: alışta tutar + komisyon, satışta tutar - komisyon. */
export function calcTradeTotal(side: "BUY" | "SELL", notional: string, fee: string): Decimal {
  const n = new Decimal(notional);
  const f = new Decimal(fee);
  return side === "BUY" ? n.plus(f) : n.minus(f);
}

/** Açık LIMIT BUY emirlerinde ayrılmış tutarı hesaplar (`cash - available_cash`). */
export function calcReservedCash(
  cash?: string | null,
  availableCash?: string | null
): Decimal | null {
  if (!cash || !availableCash) return null;
  try {
    const reserved = new Decimal(cash).minus(availableCash);
    return reserved.gt(0) ? reserved : null;
  } catch {
    return null;
  }
}

export type PriceValidation =
  | { valid: true; normalized: string; value: Decimal }
  | { valid: false; error: string };

/**
 * Fiyat girdisini (alarm / limit / stop) `decimal.js` ve sözleşme (#99, #122) sınırlarıyla doğrular:
 * Sadece düz pozitif ondalık (NaN, Infinity, 1e5 yasak), en fazla 12 tam + 8 ondalık hane, > 0.
 */
export function validatePriceInput(raw: string): PriceValidation {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { valid: false, error: "Fiyat girin." };
  }
  if (!/^\d+(\.\d+)?$/.test(trimmed)) {
    return { valid: false, error: "Geçerli bir pozitif fiyat girin." };
  }
  const [intPart, fracPart = ""] = trimmed.split(".");
  if (intPart.replace(/^0+/, "").length > 12 || fracPart.length > 8) {
    return { valid: false, error: "Fiyat en fazla 12 tam ve 8 ondalık basamak olabilir." };
  }
  let value: Decimal;
  try {
    value = new Decimal(trimmed);
  } catch {
    return { valid: false, error: "Geçerli bir fiyat girin." };
  }
  if (!value.isFinite() || value.lte(0)) {
    return { valid: false, error: "Fiyat sıfırdan büyük olmalıdır." };
  }
  return { valid: true, value, normalized: value.toFixed(8) };
}

export type TransferValidation =
  | { valid: true; normalized: string }
  | { valid: false; error: string };

/**
 * Cüzdan yatırma/çekme tutarını sözleşmeye (#122) göre `decimal.js` ile doğrular:
 * 0 < tutar <= 1.000.000, en fazla 12 tam + 8 ondalık hane, çekmede <= available_cash.
 */
export function validateTransferAmount(
  raw: string,
  kind: "DEPOSIT" | "WITHDRAW",
  availableCash?: string | null
): TransferValidation {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { valid: false, error: "Tutar girin." };
  }
  if (!/^\d+(\.\d+)?$/.test(trimmed)) {
    return { valid: false, error: "Geçerli bir pozitif tutar girin." };
  }
  const [intPart, fracPart = ""] = trimmed.split(".");
  if (intPart.replace(/^0+/, "").length > 12 || fracPart.length > 8) {
    return { valid: false, error: "Tutar en fazla 12 tam ve 8 ondalık basamak olabilir." };
  }
  let amount: Decimal;
  try {
    amount = new Decimal(trimmed);
  } catch {
    return { valid: false, error: "Geçerli bir tutar girin." };
  }
  if (!amount.isFinite() || amount.lte(0)) {
    return { valid: false, error: "Tutar sıfırdan büyük olmalıdır." };
  }
  if (amount.gt(MAX_TRANSFER_AMOUNT)) {
    return { valid: false, error: "Tek seferde en fazla 1,000,000 USDT işlem yapılabilir." };
  }
  if (kind === "WITHDRAW" && availableCash != null) {
    try {
      const avail = new Decimal(availableCash);
      if (amount.gt(avail)) {
        return { valid: false, error: "Yetersiz kullanılabilir bakiye." };
      }
    } catch {
      /* backend yine doğrular */
    }
  }
  return { valid: true, normalized: amount.toFixed(8) };
}
