import Decimal from "decimal.js";
import { STEP_SIZES } from "./orderPreview";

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
  return value === null ? "—" : new Decimal(value).toFixed(digits);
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
