import { describe, expect, it } from "vitest";
import { digitsOf } from "./orderPreview";
import { COIN_NAMES, filterCoinsByQuery, formatPair, getBaseAsset, getCoinName } from "./symbols";

describe("symbols (12 sembol ve bilinmeyen sembol desteği #157)", () => {
  it("12 sembolün tamamı için görünen ad ve Binance uyumlu fiyat basamağı döner", () => {
    const allTwelve = [
      "BTCUSDT",
      "ETHUSDT",
      "BNBUSDT",
      "XRPUSDT",
      "SOLUSDT",
      "DOGEUSDT",
      "TRXUSDT",
      "ADAUSDT",
      "LINKUSDT",
      "LTCUSDT",
      "AVAXUSDT",
      "NEARUSDT",
    ];
    expect(Object.keys(COIN_NAMES)).toHaveLength(12);
    for (const sym of allTwelve) {
      expect(getCoinName(sym)).not.toBe(sym);
    }
    expect(getCoinName("DOGEUSDT")).toBe("Dogecoin");
    expect(getCoinName("NEARUSDT")).toBe("NEAR Protocol");
    expect(digitsOf("DOGEUSDT")).toBe(5);
    expect(digitsOf("ADAUSDT")).toBe(4);
    expect(digitsOf("LINKUSDT")).toBe(3);
    expect(digitsOf("LTCUSDT")).toBe(2);
  });

  it("eşlemede olmayan veya USDT dışı sembolde ekranı bozmadan sembol kodunu döner", () => {
    expect(getCoinName("PEPEUSDT")).toBe("PEPEUSDT");
    expect(formatPair("PEPEUSDT")).toBe("PEPE/USDT");
    expect(getBaseAsset("PEPEUSDT")).toBe("PEPE");
    expect(formatPair("CUSTOM")).toBe("CUSTOM");
    expect(getBaseAsset("CUSTOM")).toBe("CUSTOM");
    expect(digitsOf("PEPEUSDT")).toBe(2);
  });

  it("filterCoinsByQuery kod, çift veya coin adına göre büyük/küçük harf duyarsız filtreler", () => {
    const list = [{ symbol: "BTCUSDT" }, { symbol: "DOGEUSDT" }, { symbol: "AVAXUSDT" }];
    expect(filterCoinsByQuery(list, "")).toHaveLength(3);
    expect(filterCoinsByQuery(list, "doge")).toEqual([{ symbol: "DOGEUSDT" }]);
    expect(filterCoinsByQuery(list, "Avalanche")).toEqual([{ symbol: "AVAXUSDT" }]);
    expect(filterCoinsByQuery(list, "btc/usdt")).toEqual([{ symbol: "BTCUSDT" }]);
    expect(filterCoinsByQuery(list, "olmayan")).toEqual([]);
  });
});
