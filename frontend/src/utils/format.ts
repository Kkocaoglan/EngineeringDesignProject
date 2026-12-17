import Decimal from "decimal.js";

const MAX_TRANSFER_AMOUNT = new Decimal("1000000");

/**
 * Merkezi para/fiyat biçimleyici (decimal.js, #160):
 * Binlik ayırıcı ve sabit ondalık basamak uygular; `-0.00` oluşumunu engeller.
 */
export function formatMoney(s: string, digits = 2): string {
  try {
    const rounded = new Decimal(s).toDecimalPlaces(digits);
    const normalized = rounded.isZero() ? new Decimal(0) : rounded;
    const [int, frac] = normalized.toFixed(digits).split(".");
    const neg = int.startsWith("-");
    const body = (neg ? int.slice(1) : int).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return `${neg ? "-" : ""}${body}${frac ? "." + frac : ""}`;
  } catch {
    return s;
  }
}

/** Coin miktarını üstel gösterim, `-0` ve gereksiz sıfır olmadan biçimlendirir. */
export function formatQty(s: string): string {
  try {
    const d = new Decimal(s);
    if (d.isZero()) return "0";
    return d.toFixed();
  } catch {
    return s;
  }
}

/** Piyasa fiyatını merkezi biçimleyiciyle istenen basamakta gösterir; boşsa "—" döner. */
export function formatPrice(value: string | null, digits = 2): string {
  if (value === null) return "—";
  return formatMoney(value, digits);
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
export function isDustPosition(quantity: string, stepSize?: string | null): boolean {
  if (!stepSize) return false;
  try {
    const q = new Decimal(quantity);
    const step = new Decimal(stepSize);
    return step.gt(0) && q.gt(0) && q.lt(step);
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

/**
 * Bir sembol için satışa uygun coin miktarını hesaplar (`eldeki - açık satış emirleri`, >= 0).
 */
export function calcAvailableSellQty(
  heldQuantity: string | null | undefined,
  openSellQuantities: string[]
): { held: Decimal; reserved: Decimal; available: Decimal } {
  let held = new Decimal(0);
  if (heldQuantity) {
    try {
      const parsed = new Decimal(heldQuantity);
      if (parsed.isFinite() && parsed.gt(0)) held = parsed;
    } catch {
      /* geçersiz değer */
    }
  }
  let reserved = new Decimal(0);
  for (const raw of openSellQuantities) {
    try {
      const q = new Decimal(raw);
      if (q.isFinite() && q.gt(0)) reserved = reserved.plus(q);
    } catch {
      /* geçersiz değer */
    }
  }
  const diff = held.minus(reserved);
  return {
    held,
    reserved,
    available: diff.gt(0) ? diff : new Decimal(0),
  };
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

/**
 * Fiyat alarmının mevcut canlı fiyata göre anında tetiklenip tetiklenmeyeceğini kontrol eder (#186):
 * ABOVE için hedef <= güncel fiyat, BELOW için hedef >= güncel fiyat ise true döner.
 */
export function isImmediateAlertTrigger(
  direction: "ABOVE" | "BELOW",
  rawTargetPrice: string,
  currentBid: string | null
): boolean {
  if (!currentBid) return false;
  const check = validatePriceInput(rawTargetPrice);
  if (!check.valid) return false;
  try {
    const bid = new Decimal(currentBid);
    if (!bid.isFinite() || bid.lte(0)) return false;
    return direction === "ABOVE" ? check.value.lte(bid) : check.value.gte(bid);
  } catch {
    return false;
  }
}

/**
 * Pozisyon yüzdelik K/Z (% ROI) hesabını decimal.js ile kesin yapar (#186):
 * `(unrealizedPnl / (avgCost * quantity)) * 100`.
 */
export function calcPositionRoiPct(
  avgCost: string,
  quantity: string,
  unrealizedPnl: string
): Decimal | null {
  try {
    const costBasis = new Decimal(avgCost).mul(new Decimal(quantity));
    if (!costBasis.isFinite() || costBasis.lte(0)) return null;
    const pnl = new Decimal(unrealizedPnl);
    if (!pnl.isFinite()) return null;
    return pnl.div(costBasis).mul(100);
  } catch {
    return null;
  }
}

/**
 * E-posta adresinin yerel kısmını üst çubukta gizlilik için maskeler (#185):
 * ör. `ardakirat@gmail.com` -> `ard***@gmail.com`, `ab@x.com` -> `a***@x.com`.
 */
export function maskEmail(email: string): string {
  const trimmed = email.trim();
  const atIdx = trimmed.indexOf("@");
  if (atIdx <= 0) return trimmed;
  const local = trimmed.slice(0, atIdx);
  const domain = trimmed.slice(atIdx);
  const keep = local.length <= 2 ? 1 : local.length === 3 ? 2 : 3;
  return `${local.slice(0, keep)}***${domain}`;
}

/** Üst çubukta kullanıcı adını, yoksa maskelenmiş e-postayı döner (#185). */
export function formatUserDisplayName(user: { username?: string | null; email: string }): string {
  const uname = user.username?.trim();
  if (uname) return uname;
  return maskEmail(user.email);
}

const USERNAME_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$/;

/** Kayıt formunda isteğe bağlı kullanıcı adı doğrulaması (backend #184 ile uyumlu). */
export function validateUsernameInput(raw: string, en = false): string | null {
  const cleaned = raw.trim();
  if (!cleaned) return null;
  if (cleaned.length < 3 || cleaned.length > 32) {
    return en
      ? "Username must be between 3 and 32 characters."
      : "Kullanıcı adı 3 ile 32 karakter arasında olmalıdır.";
  }
  if (!USERNAME_RE.test(cleaned)) {
    return en
      ? "Username must start with a letter or digit and only contain English letters, digits, '.', '_' or '-'."
      : "Kullanıcı adı harf veya rakamla başlamalı; yalnızca İngilizce harf, rakam, '.', '_' ve '-' içerebilir.";
  }
  return null;
}

/** Kayıt formunda şifre gücü ön doğrulaması (backend #184 ile uyumlu: ≥8 karakter, en az 1 harf ve 1 rakam). */
export function validatePasswordStrength(password: string, en = false): string | null {
  const hasLetter = /\p{L}/u.test(password);
  const hasDigit = /\d/.test(password);
  if (password.length < 8 || !hasLetter || !hasDigit) {
    return en
      ? "Password must be at least 8 characters and include at least one letter and one number."
      : "Şifre en az 8 karakter olmalı ve en az bir harf ile bir rakam içermelidir.";
  }
  return null;
}

/**
 * Ondalık ayırıcı olarak girilen virgülü noktaya çevirir ve baştaki/sondaki boşlukları kırpar (#178).
 */
export function normalizeDecimalInput(raw: string): string {
  return raw.trim().replace(/,/g, ".");
}

/**
 * Emir miktarı veya tutarı (USDT) için canlı girdi doğrulaması (#178).
 * Boş girişte null döner; geçersiz değerde butonun neden kilitli olduğunu açıklayan kısa mesaj döner.
 */
export function validatePositiveDecimalInput(
  raw: string,
  kind: "QUANTITY" | "QUOTE_AMOUNT",
  en = false
): string | null {
  if (!raw.trim()) return null;
  const normalized = normalizeDecimalInput(raw);
  if (!/^\d+(\.\d+)?$/.test(normalized)) {
    return en
      ? "Enter a valid positive number (e.g. 0.01)."
      : "Geçerli bir pozitif sayı girin (ör. 0.01).";
  }
  const [intPart, fracPart = ""] = normalized.split(".");
  if (kind === "QUOTE_AMOUNT" && (intPart.replace(/^0+/, "").length > 12 || fracPart.length > 8)) {
    return en
      ? "Amount can have at most 12 integer and 8 decimal digits."
      : "Tutar en fazla 12 tam ve 8 ondalık basamak olabilir.";
  }
  try {
    const val = new Decimal(normalized);
    if (!val.isFinite() || val.lte(0)) {
      return kind === "QUOTE_AMOUNT"
        ? en
          ? "Amount must be greater than zero."
          : "Tutar sıfırdan büyük olmalıdır."
        : en
          ? "Quantity must be greater than zero."
          : "Miktar sıfırdan büyük olmalıdır.";
    }
  } catch {
    return en
      ? "Enter a valid positive number (e.g. 0.01)."
      : "Geçerli bir pozitif sayı girin (ör. 0.01).";
  }
  return null;
}

export type PriceValidation =
  | { valid: true; normalized: string; value: Decimal }
  | { valid: false; error: string };

/**
 * Fiyat girdisini (alarm / limit / stop) `decimal.js` ve sözleşme (#99, #122) sınırlarıyla doğrular:
 * Sadece düz pozitif ondalık (NaN, Infinity, 1e5 yasak), en fazla 12 tam + 8 ondalık hane, > 0.
 * Virgül ondalık ayırıcı olarak kabul edilir (#178).
 */
export function validatePriceInput(raw: string): PriceValidation {
  const trimmed = normalizeDecimalInput(raw);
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
  const trimmed = normalizeDecimalInput(raw);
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
