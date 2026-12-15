import { describe, expect, it } from "vitest";
import {
  formatAlertNotification,
  formatOrderUpdateNotification,
  type AlertEventPayload,
  type OrderEventPayload,
} from "./notifications";

describe("formatAlertNotification (#127)", () => {
  const baseAlert: AlertEventPayload = {
    id: "a-1",
    symbol: "BTCUSDT",
    direction: "ABOVE",
    price: "100000.00000000",
    status: "TRIGGERED",
    created_at: "2026-12-15T10:00:00Z",
    triggered_at: "2026-12-15T10:05:00Z",
    triggered_price: "100012.00000000",
  };

  it("ABOVE tetiklenmesinde Türkçe bildirim metnini hedef ve güncel fiyatla üretir", () => {
    expect(formatAlertNotification(baseAlert, false)).toBe(
      "BTC 100,000.00 değerinin üstüne çıktı (şu an 100,012.00)"
    );
  });

  it("BELOW tetiklenmesinde Türkçe ve İngilizce bildirim metinlerini üretir", () => {
    const below: AlertEventPayload = {
      ...baseAlert,
      direction: "BELOW",
      triggered_price: "99980.00000000",
    };
    expect(formatAlertNotification(below, false)).toContain("altına indi");
    expect(formatAlertNotification(below, true)).toBe(
      "BTC dropped below 100,000.00 (now 99,980.00)"
    );
  });
});

describe("formatOrderUpdateNotification (#127)", () => {
  const baseOrder: OrderEventPayload = {
    order_id: "o-1",
    status: "FILLED",
    type: "LIMIT",
    side: "BUY",
    symbol: "BTCUSDT",
    quantity: "0.01000000",
    limit_price: "95000.00000000",
    stop_price: null,
    reject_reason: null,
    trade_id: "t-1",
    created_at: "2026-12-15T10:00:00Z",
  };

  it("FILLED durumunda gerçekleşti metni üretir", () => {
    expect(formatOrderUpdateNotification(baseOrder, false)).toBe(
      "Limit alım emriniz gerçekleşti (BTC/USDT)"
    );
  });

  it("REJECTED durumunda reject_reason kodunu Türkçe mesaja çevirir", () => {
    const rejected: OrderEventPayload = {
      ...baseOrder,
      status: "REJECTED",
      reject_reason: "INSUFFICIENT_FUNDS",
    };
    expect(formatOrderUpdateNotification(rejected, false)).toBe(
      "Limit alım emriniz reddedildi: Yetersiz bakiye."
    );
  });

  it("STOP CANCELLED durumunda stop-zarar iptal metni üretir", () => {
    const cancelled: OrderEventPayload = {
      ...baseOrder,
      type: "STOP",
      side: "SELL",
      status: "CANCELLED",
      limit_price: null,
      stop_price: "90000.00000000",
    };
    expect(formatOrderUpdateNotification(cancelled, false)).toBe(
      "Stop-zarar satış emriniz iptal edildi (BTC/USDT)"
    );
  });
});
