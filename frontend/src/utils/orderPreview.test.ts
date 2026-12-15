import Decimal from "decimal.js";
import { describe, expect, it } from "vitest";
import {
  buildOrderPayload,
  calcPreview,
  digitsOf,
  floorToStep,
  formatOrderSuccess,
  getOrderErrorMessage,
  STEP_SIZES,
} from "./orderPreview";

describe("floorToStep (adım yuvarlama)", () => {
  it("adımın tam katı olan miktarı değiştirmez", () => {
    const res = floorToStep(new Decimal("0.01"), new Decimal("0.00001"));
    expect(res.toFixed(5)).toBe("0.01000");
  });

  it("ara değerleri daima aşağı yuvarlar, asla yukarı yuvarlamaz", () => {
    const res = floorToStep(new Decimal("0.019999"), new Decimal("0.001"));
    expect(res.toFixed(3)).toBe("0.019");
  });

  it("adım değerinden küçük pozitif miktarı sıfıra indirir", () => {
    const res = floorToStep(new Decimal("0.09"), new Decimal("0.1"));
    expect(res.toFixed()).toBe("0");
  });
});

describe("calcPreview (decimal.js emir önizlemesi)", () => {
  it("alışta komisyon, toplam tutar, kalan bakiye ve maxQty değerlerini hassasiyetle hesaplar", () => {
    const p = calcPreview("BUY", "100010.00", "0.01", STEP_SIZES.BTCUSDT, "10000.00");
    expect(p).not.toBeNull();
    expect(p!.qty.toFixed(5)).toBe("0.01000");
    expect(p!.fee.toFixed(4)).toBe("1.0001");
    expect(p!.total.toFixed(4)).toBe("1001.1001");
    expect(p!.remaining!.toFixed(4)).toBe("8998.8999");
    expect(p!.insufficient).toBe(false);
    expect(p!.rounded).toBe(false);
    expect(p!.tooSmall).toBe(false);
    expect(p!.dec).toBe(5);
  });

  it("satışta toplamdan komisyonu düşer ve nakit bakiye kontrolü uygulamaz", () => {
    const p = calcPreview("SELL", "2500.00", "2", STEP_SIZES.ETHUSDT, "0");
    expect(p).not.toBeNull();
    expect(p!.fee.toFixed(4)).toBe("5.0000");
    expect(p!.total.toFixed(2)).toBe("4995.00");
    expect(p!.remaining).toBeNull();
    expect(p!.maxQty).toBeNull();
    expect(p!.insufficient).toBe(false);
  });

  it("adım katı olmayan girişi aşağı yuvarlar ve rounded bayrağını true yapar", () => {
    const p = calcPreview("BUY", "500", "1.23456", STEP_SIZES.BNBUSDT, "10000");
    expect(p).not.toBeNull();
    expect(p!.qty.toFixed(3)).toBe("1.234");
    expect(p!.rounded).toBe(true);
    expect(p!.tooSmall).toBe(false);
  });

  it("en küçük adımın altındaki miktar için tooSmall true döner", () => {
    const p = calcPreview("BUY", "0.50", "0.05", STEP_SIZES.XRPUSDT, "1000");
    expect(p).not.toBeNull();
    expect(p!.qty.toFixed()).toBe("0");
    expect(p!.tooSmall).toBe(true);
  });

  it("toplam tutar nakdi aşıyorsa insufficient true ve kalan bakiye negatif olur", () => {
    const p = calcPreview("BUY", "100000", "0.2", STEP_SIZES.BTCUSDT, "10000");
    expect(p).not.toBeNull();
    expect(p!.insufficient).toBe(true);
    expect(p!.remaining!.lt(0)).toBe(true);
  });

  it("hesaplanan maxQty ile verilen alış emri komisyon dahil bakiyeyi asla aşmaz", () => {
    const cash = "10000";
    const price = "99999.99";
    const step = STEP_SIZES.BTCUSDT;
    const p = calcPreview("BUY", price, "0.01", step, cash);
    expect(p).not.toBeNull();

    const maxCheck = calcPreview("BUY", price, p!.maxQty!.toFixed(p!.dec), step, cash);
    expect(maxCheck).not.toBeNull();
    expect(maxCheck!.insufficient).toBe(false);
    expect(maxCheck!.total.lte(new Decimal(cash))).toBe(true);
  });

  it("geçersiz, boş, sıfır veya negatif değerlerde null döner", () => {
    expect(calcPreview("BUY", "100", "", "0.01", "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "abc", "0.01", "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "0", "0.01", "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "-1", "0.01", "1000")).toBeNull();
    expect(calcPreview("BUY", "0", "1", "0.01", "1000")).toBeNull();
  });
});

describe("emir hata eşleme, basamak ve başarı metni", () => {
  it("bilinen hata kodlarını Türkçe mesaja çevirir, bilinmeyende varsayılan döner", () => {
    expect(getOrderErrorMessage("INSUFFICIENT_FUNDS")).toBe("Yetersiz bakiye.");
    expect(getOrderErrorMessage("QUOTE_STALE")).toContain("Canlı fiyat alınamıyor");
    expect(getOrderErrorMessage("UNKNOWN_CODE")).toBe("Emir reddedildi.");
    expect(digitsOf("XRPUSDT")).toBe(4);
    expect(digitsOf("BTCUSDT")).toBe(2);

    const text = formatOrderSuccess({
      symbol: "BTCUSDT",
      quantity: "0.01000000",
      fill_price: "100010.00000000",
      fee: "1.00010000",
      cash_after: "8998.89990000",
    });
    expect(text).toContain("0.01 BTCUSDT");
    expect(text).toContain("100010.00 USDT");
    expect(text).toContain("8998.90 USDT");
  });

  it("yeni limit/stop ve alarm hata kodlarını Türkçe mesaja çevirir", () => {
    expect(getOrderErrorMessage("TOO_MANY_OPEN_ORDERS")).toContain("20 açık emir");
    expect(getOrderErrorMessage("TOO_MANY_ALERTS")).toContain("20 aktif");
    expect(getOrderErrorMessage("ORDER_NOT_OPEN")).toContain("açık değil");
    expect(getOrderErrorMessage("ORDER_NOT_FOUND")).toBe("Emir bulunamadı.");
    expect(getOrderErrorMessage("ALERT_NOT_FOUND")).toBe("Fiyat alarmı bulunamadı.");
  });

  it("buildOrderPayload MARKET, LIMIT ve STOP emirleri için sözleşmeye uygun gövde üretir", () => {
    expect(
      buildOrderPayload({
        symbol: "BTCUSDT",
        side: "BUY",
        type: "MARKET",
        quantity: "0.01",
        expectedPrice: "100010.00",
      })
    ).toEqual({
      symbol: "BTCUSDT",
      side: "BUY",
      quantity: "0.01",
      expected_price: "100010.00",
    });

    expect(
      buildOrderPayload({
        symbol: "BTCUSDT",
        side: "BUY",
        type: "LIMIT",
        quantity: "0.01",
        limitPrice: "95000.00",
      })
    ).toEqual({
      symbol: "BTCUSDT",
      side: "BUY",
      type: "LIMIT",
      quantity: "0.01",
      limit_price: "95000.00",
    });

    expect(
      buildOrderPayload({
        symbol: "BTCUSDT",
        side: "BUY",
        type: "STOP",
        quantity: "0.01",
        stopPrice: "90000.00",
      })
    ).toEqual({
      symbol: "BTCUSDT",
      side: "SELL",
      type: "STOP",
      quantity: "0.01",
      stop_price: "90000.00",
    });

    const openMsg = formatOrderSuccess({
      status: "OPEN",
      type: "LIMIT",
      symbol: "BTCUSDT",
      quantity: "0.01",
      limit_price: "95000.00",
    });
    expect(openMsg).toContain("Limit emri oluşturuldu");
    expect(openMsg).toContain("95000.00 USDT");
  });
});
