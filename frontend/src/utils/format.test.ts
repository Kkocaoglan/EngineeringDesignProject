import { describe, expect, it } from "vitest";
import {
  calcAvailableSellQty,
  calcPositionRoiPct,
  calcReservedCash,
  calcTradeTotal,
  formatMoney,
  formatPrice,
  formatQty,
  formatUserDisplayName,
  isDustPosition,
  isImmediateAlertTrigger,
  maskEmail,
  normalizeDecimalInput,
  signClass,
  validatePasswordStrength,
  validatePositiveDecimalInput,
  validatePriceInput,
  validateTransferAmount,
  validateUsernameInput,
} from "./format";

describe("formatMoney (para biçimlendirme)", () => {
  it("binlik ayırıcı ve 2 ondalık basamak uygular", () => {
    expect(formatMoney("10000")).toBe("10,000.00");
    expect(formatMoney("1234567.891")).toBe("1,234,567.89");
  });

  it("negatif tutarları, -0.00 normalizasyonunu ve özel ondalık basamağı doğru biçimlendirir (#160)", () => {
    expect(formatMoney("-1250.5")).toBe("-1,250.50");
    expect(formatMoney("-0.0001", 2)).toBe("0.00");
    expect(formatMoney("-0", 2)).toBe("0.00");
    expect(formatMoney("0.12345", 4)).toBe("0.1235");
  });

  it("geçersiz metin geldiğinde hata fırlatmadan ham değeri döner", () => {
    expect(formatMoney("gecersiz")).toBe("gecersiz");
  });
});

describe("formatQty ve formatPrice", () => {
  it("çok küçük miktarları üstel gösterim olmadan ve sondaki sıfırları atarak yazar", () => {
    expect(formatQty("0.00000010")).toBe("0.0000001");
    expect(formatQty("1.50000000")).toBe("1.5");
  });

  it("fiyat null ise tire, geçersiz metinde ham değer, dolu ise merkezi biçimleyiciyle döner (#160)", () => {
    expect(formatPrice(null)).toBe("—");
    expect(formatPrice("gecersiz")).toBe("gecersiz");
    expect(formatPrice("0.51234", 4)).toBe("0.5123");
    expect(formatPrice("100010", 2)).toBe("100,010.00");
    expect(formatQty("-0.000")).toBe("0");
  });

  it("calcAvailableSellQty eldeki miktardan açık satış emirlerini düşer ve 0 altına inmez (#160)", () => {
    const res = calcAvailableSellQty("1.5", ["0.25", "0.5"]);
    expect(res.held.toFixed()).toBe("1.5");
    expect(res.reserved.toFixed()).toBe("0.75");
    expect(res.available.toFixed()).toBe("0.75");

    const clamped = calcAvailableSellQty("0.5", ["0.8"]);
    expect(clamped.available.toFixed()).toBe("0");
  });
});

describe("signClass (K/Z renk sınıfı)", () => {
  it("pozitifte price-up, negatifte price-down, sıfır ve geçersizde boş string döner", () => {
    expect(signClass("12.34")).toBe("price-up");
    expect(signClass("-0.0001")).toBe("price-down");
    expect(signClass("0")).toBe("");
    expect(signClass("abc")).toBe("");
  });
});

describe("isDustPosition (satılamayan kırıntı tespiti)", () => {
  it("miktar sıfırdan büyük ama adımın altındaysa true, adım veya üstündeyse false döner", () => {
    expect(isDustPosition("0.000009", "0.00001000")).toBe(true);
    expect(isDustPosition("0.00001", "0.00001000")).toBe(false);
    expect(isDustPosition("0.05", "0.10000000")).toBe(true);
    expect(isDustPosition("0.1", "0.10000000")).toBe(false);
  });

  it("sıfır miktar, negatif değer veya eksik step_size durumunda false döner", () => {
    expect(isDustPosition("0", "0.00001000")).toBe(false);
    expect(isDustPosition("-0.000001", "0.00001000")).toBe(false);
    expect(isDustPosition("0.000001", null)).toBe(false);
    expect(isDustPosition("0.000001", undefined)).toBe(false);
  });
});

describe("calcTradeTotal (işlem geçmişi toplam hesabı)", () => {
  it("alış işleminde 0.1 + 0.2 gibi float hatalarına düşmeden kesin toplam hesaplar", () => {
    expect(calcTradeTotal("BUY", "1000.10000000", "1.00010000").toFixed(4)).toBe("1001.1001");
    expect(calcTradeTotal("BUY", "0.1", "0.2").toFixed()).toBe("0.3");
  });

  it("satış işleminde tutardan komisyonu hassasiyet kaybı olmadan çıkarır", () => {
    const total = calcTradeTotal("SELL", "1000.00000000", "1.00000000");
    expect(total.toFixed(4)).toBe("999.0000");
  });
});

describe("calcReservedCash ve validateTransferAmount (#127)", () => {
  it("cash > available_cash iken ayrılmış tutarı Decimal ile döner, eşitse null döner", () => {
    const reserved = calcReservedCash("10000.00000000", "9049.05000000");
    expect(reserved?.toFixed(2)).toBe("950.95");
    expect(calcReservedCash("10000.00000000", "10000.00000000")).toBeNull();
    expect(calcReservedCash(undefined, "10000")).toBeNull();
  });

  it("geçerli yatırma/çekme tutarını 8 ondalıklı string olarak onaylar", () => {
    expect(validateTransferAmount("500.25", "DEPOSIT")).toEqual({
      valid: true,
      normalized: "500.25000000",
    });
    expect(validateTransferAmount("200", "WITHDRAW", "500.00000000")).toEqual({
      valid: true,
      normalized: "200.00000000",
    });
  });

  it("sıfır, negatif, 1 milyon üstü, 8 ondalıktan uzun veya bakiyeyi aşan tutarı reddeder", () => {
    expect(validateTransferAmount("0", "DEPOSIT").valid).toBe(false);
    expect(validateTransferAmount("-50", "DEPOSIT").valid).toBe(false);
    expect(validateTransferAmount("1000001", "DEPOSIT").valid).toBe(false);
    expect(validateTransferAmount("1.123456789", "DEPOSIT").valid).toBe(false);
    expect(validateTransferAmount("600", "WITHDRAW", "500.00000000").valid).toBe(false);
  });

  it("validatePriceInput NaN, Infinity, bilimsel gösterim (1e5) ve 9 ondalığı reddeder", () => {
    expect(validatePriceInput("NaN").valid).toBe(false);
    expect(validatePriceInput("Infinity").valid).toBe(false);
    expect(validatePriceInput("1e5").valid).toBe(false);
    expect(validatePriceInput("0.123456789").valid).toBe(false);
    expect(validatePriceInput("0").valid).toBe(false);
    expect(validatePriceInput("-10").valid).toBe(false);
    const ok = validatePriceInput("0.5125");
    expect(ok.valid).toBe(true);
    if (ok.valid) expect(ok.normalized).toBe("0.51250000");
  });

  it("virgüllü ondalık girdileri noktaya çevirir ve geçersiz girişleri yakalar (#178)", () => {
    expect(normalizeDecimalInput(" 0,01 ")).toBe("0.01");
    expect(normalizeDecimalInput("95000,50")).toBe("95000.50");

    const commaPrice = validatePriceInput("95000,5");
    expect(commaPrice.valid).toBe(true);
    if (commaPrice.valid) expect(commaPrice.normalized).toBe("95000.50000000");
    expect(validatePriceInput("95,000,5").valid).toBe(false);

    expect(validatePositiveDecimalInput("", "QUANTITY")).toBeNull();
    expect(validatePositiveDecimalInput("0,01", "QUANTITY")).toBeNull();
    expect(validatePositiveDecimalInput("100,50", "QUOTE_AMOUNT")).toBeNull();
    expect(validatePositiveDecimalInput("abc", "QUANTITY")).toContain("pozitif sayı");
    expect(validatePositiveDecimalInput("0,0,1", "QUANTITY")).toContain("pozitif sayı");
    expect(validatePositiveDecimalInput("0", "QUANTITY")).toContain("sıfırdan büyük");
    expect(validatePositiveDecimalInput("0", "QUOTE_AMOUNT", true)).toContain("greater than zero");
  });

  it("alarm anında tetiklenme uyarısı ve pozisyon % ROI hesabı decimal.js ile doğru çalışır (#186)", () => {
    expect(isImmediateAlertTrigger("ABOVE", "100000", "100000")).toBe(true);
    expect(isImmediateAlertTrigger("ABOVE", "99000,5", "100000")).toBe(true);
    expect(isImmediateAlertTrigger("ABOVE", "100001", "100000")).toBe(false);
    expect(isImmediateAlertTrigger("BELOW", "100000", "100000")).toBe(true);
    expect(isImmediateAlertTrigger("BELOW", "100500", "100000")).toBe(true);
    expect(isImmediateAlertTrigger("BELOW", "99999.99", "100000")).toBe(false);
    expect(isImmediateAlertTrigger("ABOVE", "", "100000")).toBe(false);
    expect(isImmediateAlertTrigger("ABOVE", "99000", null)).toBe(false);

    expect(calcPositionRoiPct("100", "2", "25")?.toFixed(2)).toBe("12.50");
    expect(calcPositionRoiPct("100", "2", "-10")?.toFixed(2)).toBe("-5.00");
    expect(calcPositionRoiPct("0", "2", "10")).toBeNull();
    expect(calcPositionRoiPct("100", "0", "10")).toBeNull();
  });

  it("e-posta maskeleme, kullanıcı adı gösterimi ve şifre gücü doğrulaması çalışır (#185)", () => {
    expect(maskEmail("ardakirat@gmail.com")).toBe("ard***@gmail.com");
    expect(maskEmail("ogrenci@ornek.edu.tr")).toBe("ogr***@ornek.edu.tr");
    expect(maskEmail("ab@x.com")).toBe("a***@x.com");
    expect(maskEmail("abc@x.com")).toBe("ab***@x.com");

    expect(formatUserDisplayName({ username: "arda_01", email: "ardakirat@gmail.com" })).toBe("arda_01");
    expect(formatUserDisplayName({ username: null, email: "ardakirat@gmail.com" })).toBe("ard***@gmail.com");
    expect(formatUserDisplayName({ username: "  ", email: "ardakirat@gmail.com" })).toBe("ard***@gmail.com");

    expect(validateUsernameInput("")).toBeNull();
    expect(validateUsernameInput("trader_01")).toBeNull();
    expect(validateUsernameInput("ab")).toContain("3 ile 32");
    expect(validateUsernameInput("_bad")).toContain("harf veya rakamla");

    expect(validatePasswordStrength("GucluSifre123")).toBeNull();
    expect(validatePasswordStrength("sadeceharf")).toContain("bir rakam");
    expect(validatePasswordStrength("12345678")).toContain("bir harf");
    expect(validatePasswordStrength("abc12", true)).toContain("at least 8 characters");
  });
});
