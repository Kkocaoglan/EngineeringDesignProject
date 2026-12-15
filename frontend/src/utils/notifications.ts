import { formatMoney } from "./format";
import { digitsOf, getOrderErrorMessage, type OrderType } from "./orderPreview";

export type AlertEventPayload = {
  id: string;
  symbol: string;
  direction: "ABOVE" | "BELOW";
  price: string;
  status: "ACTIVE" | "TRIGGERED" | "CANCELLED";
  created_at: string;
  triggered_at: string | null;
  triggered_price: string | null;
};

export type OrderEventPayload = {
  order_id: string;
  status: "OPEN" | "FILLED" | "CANCELLED" | "REJECTED";
  type: OrderType;
  side: "BUY" | "SELL";
  symbol: string;
  quantity: string;
  limit_price: string | null;
  stop_price: string | null;
  reject_reason: string | null;
  trade_id: string | null;
  created_at: string;
  updated_at?: string;
};

export function formatAlertNotification(alert: AlertEventPayload, en = false): string {
  const base = alert.symbol.replace("USDT", "");
  const digits = digitsOf(alert.symbol);
  const target = formatMoney(alert.price, digits);
  const current = alert.triggered_price ? formatMoney(alert.triggered_price, digits) : null;

  if (en) {
    const dirText = alert.direction === "ABOVE" ? "rose above" : "dropped below";
    return current
      ? `${base} ${dirText} ${target} (now ${current})`
      : `${base} ${dirText} ${target}`;
  }

  const dirText = alert.direction === "ABOVE" ? "üstüne çıktı" : "altına indi";
  return current
    ? `${base} ${target} değerinin ${dirText} (şu an ${current})`
    : `${base} ${target} değerinin ${dirText}`;
}

export function formatOrderUpdateNotification(order: OrderEventPayload, en = false): string {
  const pair = order.symbol.replace("USDT", "/USDT");
  const typeLabel =
    order.type === "STOP"
      ? en
        ? "Stop-loss"
        : "Stop-zarar"
      : order.type === "LIMIT"
        ? "Limit"
        : en
          ? "Market"
          : "Piyasa";
  const sideLabel =
    order.side === "BUY" ? (en ? "buy" : "alım") : en ? "sell" : "satış";

  if (order.status === "FILLED") {
    return en
      ? `${typeLabel} ${sideLabel} order filled (${pair})`
      : `${typeLabel} ${sideLabel} emriniz gerçekleşti (${pair})`;
  }
  if (order.status === "REJECTED") {
    const reason = order.reject_reason
      ? getOrderErrorMessage(order.reject_reason)
      : en
        ? "Order rejected."
        : "Emir reddedildi.";
    return en
      ? `${typeLabel} ${sideLabel} order rejected (${pair}): ${reason}`
      : `${typeLabel} ${sideLabel} emriniz reddedildi (${pair}): ${reason}`;
  }
  return en
    ? `${typeLabel} ${sideLabel} order cancelled (${pair})`
    : `${typeLabel} ${sideLabel} emriniz iptal edildi (${pair})`;
}
