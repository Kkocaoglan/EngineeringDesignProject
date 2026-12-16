import { describe, expect, it } from "vitest";
import {
  applyQuoteUpdates,
  isCoinClosed,
  mergeMarketRows,
  type CoinRow,
  type MarketRow,
} from "./marketState";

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

  it("SSE kaydı daha yeniyken bile /markets satırındaki step_size/min_notional/fee_rate korunur (#73)", () => {
    const prev: CoinRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100500.00",
        ask: "100510.00",
        spread: "10.00",
        received_at: tsNewer,
        tradeable: false,
        dir: "up",
        tick: 1,
      },
    ];
    const rows: MarketRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100000.00",
        ask: "100010.00",
        spread: "10.00",
        received_at: tsSame,
        tradeable: true,
        step_size: "0.00001000",
        min_qty: "0.00001000",
        min_notional: "5.00000000",
        fee_rate: "0.00100000",
      },
    ];

    const merged = mergeMarketRows(rows, prev);
    expect(merged[0].bid).toBe("100500.00");
    expect(merged[0].step_size).toBe("0.00001000");
    expect(merged[0].min_notional).toBe("5.00000000");
    expect(merged[0].fee_rate).toBe("0.00100000");
  });
});

describe("applyQuoteUpdates (#138)", () => {
  it("mevcut satırda tradeable:false değerini SSE quote ile true yapmaz, fiyat/spread/yön günceller", () => {
    const prev: CoinRow[] = [
      {
        symbol: "BTCUSDT",
        bid: "100000.00",
        ask: "100010.00",
        spread: "10.00",
        received_at: "2026-10-23T12:00:00.000Z",
        tradeable: false,
        dir: null,
        tick: 0,
      },
    ];

    const updated = applyQuoteUpdates(prev, [
      {
        symbol: "BTCUSDT",
        bid: "100050.00",
        ask: "100062.50",
        received_at: "2026-10-23T12:00:01.000Z",
      },
    ]);

    expect(updated).toHaveLength(1);
    expect(updated[0].tradeable).toBe(false);
    expect(updated[0].bid).toBe("100050.00");
    expect(updated[0].spread).toBe("12.5");
    expect(updated[0].dir).toBe("up");
    expect(updated[0].tick).toBe(1);
  });

  it("SSE'den ilk kez gelen sembolü tradeable:false olarak ekler (hasMarketStatus olmadan açılmaz)", () => {
    const updated = applyQuoteUpdates([], [
      {
        symbol: "ETHUSDT",
        bid: "2500.00",
        ask: "2501.25",
        received_at: "2026-10-23T12:00:01.000Z",
      },
    ]);

    expect(updated).toHaveLength(1);
    expect(updated[0].symbol).toBe("ETHUSDT");
    expect(updated[0].tradeable).toBe(false);
    expect(updated[0].spread).toBe("1.25");
    expect(isCoinClosed(updated[0], true, false, [])).toBe(true);
    expect(isCoinClosed(updated[0], true, true, [])).toBe(false);
  });
});
