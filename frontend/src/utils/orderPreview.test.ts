import Decimal from "decimal.js";
import { describe, expect, it } from "vitest";
import {
  buildOrderPayload,
  calcPercentInputValue,
  calcPreview,
  calcQuoteAmountPreview,
  candlePriceFormat,
  digitsOf,
  floorToStep,
  formatOrderSuccess,
  getOrderErrorMessage,
  mul8,
  q8,
  quantityForQuote,
  type ExchangeRules,
} from "./orderPreview";

const BTC_RULES: ExchangeRules = {
  stepSize: "0.00001000",
  minQty: "0.00001000",
  minNotional: "5.00000000",
  feeRate: "0.00100000",
};

const ETH_RULES: ExchangeRules = {
  stepSize: "0.00010000",
  minQty: "0.00010000",
  minNotional: "5.00000000",
  feeRate: "0.00100000",
};

const BNB_RULES: ExchangeRules = {
  stepSize: "0.00100000",
  minQty: "0.00100000",
  minNotional: "5.00000000",
  feeRate: "0.00100000",
};

const XRP_RULES: ExchangeRules = {
  stepSize: "0.10000000",
  minQty: "0.10000000",
  minNotional: "5.00000000",
  feeRate: "0.00100000",
};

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

describe("calcPreview (decimal.js emir önizlemesi ve backend borsa kuralları #73)", () => {
  it("alışta komisyon, toplam tutar, kalan bakiye ve maxQty değerlerini backend kurallarıyla hesaplar", () => {
    const p = calcPreview("BUY", "100010.00", "0.01", BTC_RULES, "10000.00");
    expect(p).not.toBeNull();
    expect(p!.qty.toFixed(5)).toBe("0.01000");
    expect(p!.fee.toFixed(4)).toBe("1.0001");
    expect(p!.total.toFixed(4)).toBe("1001.1001");
    expect(p!.remaining!.toFixed(4)).toBe("8998.8999");
    expect(p!.insufficient).toBe(false);
    expect(p!.rounded).toBe(false);
    expect(p!.tooSmall).toBe(false);
    expect(p!.belowMinNotional).toBe(false);
    expect(p!.belowMinQty).toBe(false);
    expect(p!.dec).toBe(5);
  });

  it("satışta toplamdan komisyonu düşer; availablePosition verilmezse maxQty null ve insufficient false kalır", () => {
    const p = calcPreview("SELL", "2500.00", "2", ETH_RULES, "0");
    expect(p).not.toBeNull();
    expect(p!.fee.toFixed(4)).toBe("5.0000");
    expect(p!.total.toFixed(2)).toBe("4995.00");
    expect(p!.remaining).toBeNull();
    expect(p!.maxQty).toBeNull();
    expect(p!.insufficient).toBe(false);

    const pNull = calcPreview("SELL", "2500.00", "2", ETH_RULES, "0", null);
    expect(pNull).not.toBeNull();
    expect(pNull!.maxQty).toBeNull();
    expect(pNull!.insufficient).toBe(false);
  });

  it("satışta eldeki miktar verilince maxQty ve insufficient hesaplar (#160)", () => {
    const p = calcPreview("SELL", "2500.00", "2", ETH_RULES, "0", "3.5");
    expect(p).not.toBeNull();
    expect(p!.fee.toFixed(4)).toBe("5.0000");
    expect(p!.total.toFixed(2)).toBe("4995.00");
    expect(p!.remaining).toBeNull();
    expect(p!.maxQty?.toFixed(4)).toBe("3.5000");
    expect(p!.insufficient).toBe(false);

    const tooMuch = calcPreview("SELL", "2500.00", "4", ETH_RULES, "0", "3.5");
    expect(tooMuch).not.toBeNull();
    expect(tooMuch!.insufficient).toBe(true);
  });

  it("adım katı olmayan girişi aşağı yuvarlar ve rounded bayrağını true yapar", () => {
    const p = calcPreview("BUY", "500", "1.23456", BNB_RULES, "10000");
    expect(p).not.toBeNull();
    expect(p!.qty.toFixed(3)).toBe("1.234");
    expect(p!.rounded).toBe(true);
    expect(p!.tooSmall).toBe(false);
  });

  it("en küçük adımın altındaki miktar için tooSmall true döner", () => {
    const p = calcPreview("BUY", "0.50", "0.05", XRP_RULES, "1000");
    expect(p).not.toBeNull();
    expect(p!.qty.toFixed()).toBe("0");
    expect(p!.tooSmall).toBe(true);
  });

  it("min_notional altındaki tutarda belowMinNotional true, üstünde false döner (#73)", () => {
    const low = calcPreview("BUY", "100010.00", "0.00002", BTC_RULES, "10000");
    expect(low).not.toBeNull();
    expect(low!.tooSmall).toBe(false);
    expect(low!.belowMinNotional).toBe(true);
    expect(low!.minNotional?.toFixed()).toBe("5");

    const ok = calcPreview("BUY", "100010.00", "0.00005", BTC_RULES, "10000");
    expect(ok).not.toBeNull();
    expect(ok!.belowMinNotional).toBe(false);
  });

  it("min_qty altındaki miktarda belowMinQty true döner ve özel fee_rate uygulanır (#73)", () => {
    const customRules: ExchangeRules = {
      stepSize: "0.01000000",
      minQty: "1.00000000",
      minNotional: "5.00000000",
      feeRate: "0.00200000",
    };
    const lowQty = calcPreview("BUY", "100", "0.5", customRules, "10000");
    expect(lowQty).not.toBeNull();
    expect(lowQty!.belowMinQty).toBe(true);
    expect(lowQty!.fee.toFixed(4)).toBe("0.1000");
  });

  it("toplam tutar nakdi aşıyorsa insufficient true ve kalan bakiye negatif olur", () => {
    const p = calcPreview("BUY", "100000", "0.2", BTC_RULES, "10000");
    expect(p).not.toBeNull();
    expect(p!.insufficient).toBe(true);
    expect(p!.remaining!.lt(0)).toBe(true);
  });

  it("hesaplanan maxQty ile verilen alış emri komisyon dahil bakiyeyi asla aşmaz", () => {
    const cash = "10000";
    const price = "99999.99";
    const p = calcPreview("BUY", price, "0.01", BTC_RULES, cash);
    expect(p).not.toBeNull();

    const maxCheck = calcPreview("BUY", price, p!.maxQty!.toFixed(p!.dec), BTC_RULES, cash);
    expect(maxCheck).not.toBeNull();
    expect(maxCheck!.insufficient).toBe(false);
    expect(maxCheck!.total.lte(new Decimal(cash))).toBe(true);
  });

  it("geçersiz, boş, sıfır, negatif değerlerde veya eksik borsa kurallarında null döner", () => {
    const rules: ExchangeRules = { stepSize: "0.01", feeRate: "0.001" };
    expect(calcPreview("BUY", "100", "", rules, "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "abc", rules, "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "0", rules, "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "-1", rules, "1000")).toBeNull();
    expect(calcPreview("BUY", "0", "1", rules, "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "1", { stepSize: null, feeRate: "0.001" }, "1000")).toBeNull();
    expect(calcPreview("BUY", "100", "1", { stepSize: "0.01", feeRate: null }, "1000")).toBeNull();
  });
});

describe("emir hata eşleme, basamak ve başarı metni", () => {
  it("sunucu error.message varsa onu önceliklendirir, yoksa koda göre Türkçe mesaj döner (#73)", () => {
    expect(
      getOrderErrorMessage("FILTER_VIOLATION", "Emir tutarı en az 5 USDT olmalıdır.")
    ).toBe("Emir tutarı en az 5 USDT olmalıdır.");
    expect(getOrderErrorMessage("FILTER_VIOLATION", "   ")).toBe(
      "Miktar veya tutar borsa kurallarına uymuyor."
    );
    expect(getOrderErrorMessage("DEPTH_EXCEEDED", null, "SELL")).not.toContain("alınamıyor");
    expect(getOrderErrorMessage("DEPTH_EXCEEDED", null, "SELL")).toContain("satılamıyor");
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
    expect(text).toContain("100,010.00 USDT");
    expect(text).toContain("8,998.90 USDT");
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
    expect(openMsg).toContain("95,000.00 USDT");
  });
});

describe("tutar (USDT) ile alım ve %25/50/75/100 butonları (#161)", () => {
  it("calcQuoteAmountPreview 100 USDT bütçeyi aşmayan en büyük step-katı miktarı ve komisyonu hesaplar", () => {
    const p = calcQuoteAmountPreview("100010.00", "100", BTC_RULES, "10000.00");
    expect(p).not.toBeNull();
    expect(p!.qty.gt(0)).toBe(true);
    expect(p!.total.lte(new Decimal("100"))).toBe(true);
    expect(p!.belowMinNotional).toBe(false);
    expect(p!.insufficient).toBe(false);
    expect(p!.qty.toFixed(5)).toBe("0.00099");
  });

  it("quantityForQuote backend money.mul (8 ondalık ROUND_HALF_EVEN) sınırında 1e-8 taşma üretmez (#161)", () => {
    // q = 0.0001, price = 10000.14995, feeRate = 0.001:
    // yuvarlamasız notional+fee = 1.001015009995 <= 1.00101501,
    // ancak backend mul() (q8 ROUND_HALF_EVEN) ile notional = 1.00001500, fee = 0.00100002 -> toplam 1.00101502 > 1.00101501.
    const price = new Decimal("10000.14995");
    const feeRate = new Decimal("0.001");
    const step = new Decimal("0.00001");
    const quoteAmount = new Decimal("1.00101501");

    const q = quantityForQuote(quoteAmount, price, feeRate, step);
    expect(q.toFixed(5)).toBe("0.00009");
    const notional = mul8(q, price);
    const fee = mul8(notional, feeRate);
    expect(notional.plus(fee).lte(quoteAmount)).toBe(true);
    expect(q8(new Decimal("1.000014995")).toFixed(8)).toBe("1.00001500");
  });

  it("calcQuoteAmountPreview min_notional altı ve bakiye aşımını yakalar", () => {
    const low = calcQuoteAmountPreview("100010.00", "3", BTC_RULES, "10000.00");
    expect(low).not.toBeNull();
    expect(low!.belowMinNotional).toBe(true);

    const over = calcQuoteAmountPreview("100010.00", "20000", BTC_RULES, "10000.00");
    expect(over).not.toBeNull();
    expect(over!.insufficient).toBe(true);
  });

  it("buildOrderPayload MARKET BUY quote_amount gövdesinde quantity göndermeden quote_amount yazar", () => {
    const payload = buildOrderPayload({
      symbol: "BTCUSDT",
      side: "BUY",
      type: "MARKET",
      quoteAmount: "100",
      expectedPrice: "100010.00",
    });
    expect(payload).toEqual({
      symbol: "BTCUSDT",
      side: "BUY",
      quote_amount: "100",
      expected_price: "100010.00",
    });
    expect("quantity" in payload).toBe(false);
  });

  it("calcPercentInputValue AL (Tutar/Miktar) ve SAT için üst sınırı aşmayan değer üretir", () => {
    expect(
      calcPercentInputValue({
        mode: "QUOTE_AMOUNT",
        side: "BUY",
        percent: 25,
        price: "100010.00",
        stepSize: BTC_RULES.stepSize,
        feeRate: BTC_RULES.feeRate,
        cash: "10000.00",
        availablePosition: "0",
      })
    ).toBe("2500.00");

    const buy100Qty = calcPercentInputValue({
      mode: "QUANTITY",
      side: "BUY",
      percent: 100,
      price: "100010.00",
      stepSize: BTC_RULES.stepSize,
      feeRate: BTC_RULES.feeRate,
      cash: "10000.00",
      availablePosition: "0",
    });
    expect(buy100Qty).not.toBeNull();
    const check = calcPreview("BUY", "100010.00", buy100Qty!, BTC_RULES, "10000.00");
    expect(check!.insufficient).toBe(false);
    expect(check!.total.lte(new Decimal("10000.00"))).toBe(true);

    expect(
      calcPercentInputValue({
        mode: "QUANTITY",
        side: "SELL",
        percent: 50,
        price: "100000.00",
        stepSize: BTC_RULES.stepSize,
        feeRate: BTC_RULES.feeRate,
        cash: "10000.00",
        availablePosition: "0.40000000",
      })
    ).toBe("0.20000");

    expect(
      calcPercentInputValue({
        mode: "QUANTITY",
        side: "SELL",
        percent: 100,
        price: "100000.00",
        stepSize: BTC_RULES.stepSize,
        feeRate: BTC_RULES.feeRate,
        cash: "10000.00",
        availablePosition: "0.40000000",
      })
    ).toBe("0.40000");
  });
});

describe("virgüllü giriş ve düşük fiyatlı coin grafik ekseni (#178)", () => {
  it("0,01 ve 0.01 aynı emir önizlemesini üretir; tutar modunda 100,50 de 100.50 ile eşittir", () => {
    const dotPreview = calcPreview("BUY", "100010.00", "0.01", BTC_RULES, "10000.00");
    const commaPreview = calcPreview("BUY", "100010.00", "0,01", BTC_RULES, "10000.00");
    expect(dotPreview).not.toBeNull();
    expect(commaPreview).not.toBeNull();
    expect(commaPreview!.qty.toFixed(5)).toBe(dotPreview!.qty.toFixed(5));
    expect(commaPreview!.fee.toFixed(8)).toBe(dotPreview!.fee.toFixed(8));
    expect(commaPreview!.total.toFixed(8)).toBe(dotPreview!.total.toFixed(8));
    expect(commaPreview!.remaining!.toFixed(8)).toBe(dotPreview!.remaining!.toFixed(8));
    expect(calcPreview("BUY", "100010.00", "0,0,1", BTC_RULES, "10000.00")).toBeNull();

    const dotQuote = calcQuoteAmountPreview("100010.00", "100.50", BTC_RULES, "10000.00");
    const commaQuote = calcQuoteAmountPreview("100010.00", "100,50", BTC_RULES, "10000.00");
    expect(dotQuote).not.toBeNull();
    expect(commaQuote).not.toBeNull();
    expect(commaQuote!.qty.toFixed(5)).toBe(dotQuote!.qty.toFixed(5));
    expect(commaQuote!.total.toFixed(8)).toBe(dotQuote!.total.toFixed(8));
  });

  it("candlePriceFormat düşük fiyatlı coinlerde en az 5 basamak, bilinmeyende 2 basamak döner", () => {
    expect(candlePriceFormat("DOGEUSDT")).toEqual({ type: "price", precision: 5, minMove: 0.00001 });
    expect(candlePriceFormat("XRPUSDT")).toEqual({ type: "price", precision: 4, minMove: 0.0001 });
    expect(candlePriceFormat("LINKUSDT")).toEqual({ type: "price", precision: 3, minMove: 0.001 });
    expect(candlePriceFormat("BTCUSDT")).toEqual({ type: "price", precision: 2, minMove: 0.01 });
    expect(candlePriceFormat("UNKNOWNUSDT")).toEqual({ type: "price", precision: 2, minMove: 0.01 });
  });
});
