import { describe, expect, it } from "vitest";
import { isCoinClosed, mergeMarketRows, type CoinRow, type MarketRow } from "./marketState";

describe("isCoinClosed (#68)", () => {
  const baseCoin = {
    symbol: "BTCUSDT",
    bid: "100000.00",
    ask: "100010.00",
    tradeable: false,
  };

  it("DOWN veya bağlantı koptuğunda symbols_closed boş olsa bile tradeable:false olan coin kapalı kalır", () => {
    expect(isCoinClosed(baseCoin, false, false, [])).toBe(true);
    expect(isCoinClosed(baseCoin, false, true, [])).toBe(true);
  });

  it("canlı ve sağlıklı market_status gelince symbols_closed dışındaki fiyatlı coin açılır", () => {
    expect(isCoinClosed(baseCoin, true, true, [])).toBe(false);
    expect(isCoinClosed(baseCoin, true, true, ["BTCUSDT"])).toBe(true);
  });

  it("bid veya ask null ise market_status sağlıklı olsa bile kapalı kalır", () => {
    expect(
      isCoinClosed({ ...baseCoin, bid: null, tradeable: true }, true, true, [])
    ).toBe(true);
  });
});

describe("mergeMarketRows (#68)", () => {
  const tsSame = "2026-10-23T12:00:05.000Z";
  const tsNewer = "2026-10-23T12:00:10.000Z";

  it("eşit zaman damgasında backend'in tradeable:false değeri SSE kaydını ezer ve dir/tick korunur", () => {
    const prev: CoinRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100000.00",
        ask: "100010.00",
        spread: "10.00",
        received_at: tsSame,
        tradeable: true,
        dir: "up",
        tick: 4,
      },
    ];
    const rows: MarketRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100000.00",
        ask: "100010.00",
        spread: "10.00",
        received_at: tsSame,
        tradeable: false,
      },
    ];

    const merged = mergeMarketRows(rows, prev);
    expect(merged).toHaveLength(1);
    expect(merged[0].tradeable).toBe(false);
    expect(merged[0].dir).toBe("up");
    expect(merged[0].tick).toBe(4);
  });

  it("SSE kaydı kesinlikle daha yeniyse (/markets eski) SSE verisi korunur", () => {
    const prev: CoinRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100500.00",
        ask: "100510.00",
        spread: "10.00",
        received_at: tsNewer,
        tradeable: true,
        dir: "up",
        tick: 2,
      },
    ];
    const rows: MarketRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100000.00",
        ask: "100010.00",
        spread: "10.00",
        received_at: tsSame,
        tradeable: false,
      },
    ];

    const merged = mergeMarketRows(rows, prev);
    expect(merged[0].bid).toBe("100500.00");
    expect(merged[0].tradeable).toBe(true);
  });
});
