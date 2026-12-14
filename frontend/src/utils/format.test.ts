import { describe, expect, it } from "vitest";
import {
  calcTradeTotal,
  formatMoney,
  formatPrice,
  formatQty,
  isDustPosition,
  signClass,
} from "./format";

describe("formatMoney (para biçimlendirme)", () => {
  it("binlik ayırıcı ve 2 ondalık basamak uygular", () => {
    expect(formatMoney("10000")).toBe("10,000.00");
    expect(formatMoney("1234567.891")).toBe("1,234,567.89");
  });

  it("negatif tutarları ve özel ondalık basamak sayısını doğru biçimlendirir", () => {
    expect(formatMoney("-1250.5")).toBe("-1,250.50");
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

  it("fiyat null ise tire, dolu ise istenen basamakla string döner", () => {
    expect(formatPrice(null)).toBe("—");
    expect(formatPrice("0.51234", 4)).toBe("0.5123");
    expect(formatPrice("100010", 2)).toBe("100010.00");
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
    expect(isDustPosition("BTCUSDT", "0.000009")).toBe(true);
    expect(isDustPosition("BTCUSDT", "0.00001")).toBe(false);
    expect(isDustPosition("XRPUSDT", "0.05")).toBe(true);
    expect(isDustPosition("XRPUSDT", "0.1")).toBe(false);
  });

  it("sıfır miktar, negatif değer veya bilinmeyen sembolde false döner", () => {
    expect(isDustPosition("BTCUSDT", "0")).toBe(false);
    expect(isDustPosition("BTCUSDT", "-0.000001")).toBe(false);
    expect(isDustPosition("UNKNOWN", "0.000001")).toBe(false);
  });
});

describe("calcTradeTotal (işlem geçmişi toplam hesabı)", () => {
  it("alış işleminde tutara komisyonu hassasiyet kaybı olmadan ekler", () => {
    const total = calcTradeTotal("BUY", "1000.10000000", "1.00010000");
    expect(total.toFixed(4)).toBe("1001.1001");
  });

  it("satış işleminde tutardan komisyonu hassasiyet kaybı olmadan çıkarır", () => {
    const total = calcTradeTotal("SELL", "1000.00000000", "1.00000000");
    expect(total.toFixed(4)).toBe("999.0000");
  });
});
