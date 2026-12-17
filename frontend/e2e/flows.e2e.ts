import { expect, test, type Page } from "@playwright/test";
import Decimal from "decimal.js";

type TradeItem = {
  id: string;
  order_id: string;
  symbol: string;
  side: "BUY" | "SELL";
  quantity: string;
  price: string;
  notional: string;
  fee: string;
  created_at: string;
};

type PositionItem = {
  symbol: string;
  quantity: string;
  avg_cost: string;
  market_value: string;
  unrealized_pnl: string;
};

type TransferMock = {
  entry_id: string;
  kind: "DEPOSIT" | "WITHDRAW";
  amount: string;
  created_at: string;
};

type OpenOrderMock = {
  order_id: string;
  status: "OPEN" | "FILLED" | "CANCELLED" | "REJECTED";
  type: "MARKET" | "LIMIT" | "STOP";
  side: "BUY" | "SELL";
  symbol: string;
  quantity: string;
  limit_price: string | null;
  stop_price: string | null;
  reject_reason: string | null;
  trade_id: string | null;
  created_at: string;
};

type AlertMock = {
  id: string;
  symbol: string;
  direction: "ABOVE" | "BELOW";
  price: string;
  status: "ACTIVE" | "TRIGGERED" | "CANCELLED";
  created_at: string;
  triggered_at: string | null;
  triggered_price: string | null;
};

type MockState = {
  loggedIn: boolean;
  email: string;
  username: string | null;
  cash: string;
  availableCash: string;
  netDeposits: string;
  tradeable: boolean;
  marketHealthy: boolean;
  sseDisconnected: boolean;
  positions: PositionItem[];
  trades: TradeItem[];
  transfers: TransferMock[];
  openOrders: OpenOrderMock[];
  alerts: AlertMock[];
  sseAlertTriggered: AlertMock | null;
  sseOrderUpdated: OpenOrderMock | null;
  idempotencyRecords: Map<string, Record<string, unknown>>;
  orderKeysSeen: string[];
  transferKeysSeen: string[];
  failFirstDepositWith502: boolean;
  failFirstOrderWith502: boolean;
  forceInsufficientFunds422: boolean;
  forceFilterViolationMessage: string | null;
};

function createInitialState(): MockState {
  return {
    loggedIn: false,
    email: "test@example.com",
    username: null,
    cash: "10000.00000000",
    availableCash: "10000.00000000",
    netDeposits: "10000.00000000",
    tradeable: true,
    marketHealthy: true,
    sseDisconnected: false,
    positions: [],
    trades: [],
    transfers: [],
    openOrders: [],
    alerts: [],
    sseAlertTriggered: null,
    sseOrderUpdated: null,
    idempotencyRecords: new Map(),
    orderKeysSeen: [],
    transferKeysSeen: [],
    failFirstDepositWith502: false,
    failFirstOrderWith502: false,
    forceInsufficientFunds422: false,
    forceFilterViolationMessage: null,
  };
}

async function setupMockApi(page: Page, state: MockState) {
  // Mock'lu E2E testleri tamamen internetsiz çalışsın; harici Google Fonts beklemesi yapmasın
  await page.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (route) =>
    route.fulfill({ status: 200, contentType: "text/css", body: "" })
  );

  // Playwright route.fulfill HTTP gövdesini anında kapattığı için gerçek EventSource
  // ilk mesajdan hemen sonra onerror(CONNECTING) tetikler. Bu test kabuğu, yalnızca
  // mock'lu testlerde /api/stream'i açık tutar; 5xx veya x-mock-sse-disconnect: 1
  // döndüğünde gerçek tarayıcı gibi CONNECTING/CLOSED onerror üretir.
  await page.addInitScript(() => {
    type Listener = (ev: Event | MessageEvent) => void;

    class MockBrowserEventSource {
      static readonly CONNECTING = 0;
      static readonly OPEN = 1;
      static readonly CLOSED = 2;

      readonly CONNECTING = 0;
      readonly OPEN = 1;
      readonly CLOSED = 2;

      readyState = 0;
      url: string;
      withCredentials: boolean;
      onopen: ((ev: Event) => void) | null = null;
      onmessage: ((ev: MessageEvent) => void) | null = null;
      onerror: ((ev: Event) => void) | null = null;

      private listeners = new Map<string, Set<Listener>>();
      private closed = false;
      private lastBody: string | null = null;
      private timer: ReturnType<typeof setTimeout> | null = null;
      private controller: AbortController | null = null;

      constructor(url: string | URL, init?: EventSourceInit) {
        this.url = String(url);
        this.withCredentials = Boolean(init?.withCredentials);
        void this.poll();
      }

      addEventListener(type: string, listener: EventListenerOrEventListenerObject) {
        const fn: Listener =
          typeof listener === "function"
            ? (ev) => listener(ev)
            : (ev) => listener.handleEvent(ev);
        let set = this.listeners.get(type);
        if (!set) {
          set = new Set();
          this.listeners.set(type, set);
        }
        set.add(fn);
      }

      removeEventListener(type: string, listener: EventListenerOrEventListenerObject) {
        const set = this.listeners.get(type);
        if (!set) return;
        for (const fn of set) {
          if (fn === listener) set.delete(fn);
        }
      }

      close() {
        this.closed = true;
        this.readyState = MockBrowserEventSource.CLOSED;
        if (this.timer !== null) {
          clearTimeout(this.timer);
          this.timer = null;
        }
        this.controller?.abort();
      }

      private dispatch(type: string, ev: Event | MessageEvent) {
        if (type === "open") this.onopen?.(ev);
        if (type === "error") this.onerror?.(ev);
        if (type === "message") this.onmessage?.(ev as MessageEvent);
        const set = this.listeners.get(type);
        if (set) {
          for (const fn of set) fn(ev);
        }
      }

      private scheduleNext() {
        if (this.closed || this.readyState === MockBrowserEventSource.CLOSED) return;
        this.timer = setTimeout(() => {
          void this.poll();
        }, 250);
      }

      private async poll() {
        if (this.closed) return;
        this.controller = new AbortController();
        try {
          const res = await fetch(this.url, {
            credentials: this.withCredentials ? "include" : "same-origin",
            headers: { Accept: "text/event-stream" },
            signal: this.controller.signal,
          });
          if (this.closed) return;

          if (!res.ok || res.headers.get("x-mock-sse-disconnect") === "1") {
            this.lastBody = null;
            this.readyState =
              res.headers.get("x-mock-sse-closed") === "1"
                ? MockBrowserEventSource.CLOSED
                : MockBrowserEventSource.CONNECTING;
            this.dispatch("error", new Event("error"));
            this.scheduleNext();
            return;
          }

          const body = await res.text();
          if (this.closed) return;

          if (this.readyState !== MockBrowserEventSource.OPEN) {
            this.readyState = MockBrowserEventSource.OPEN;
            this.dispatch("open", new Event("open"));
          }

          if (body !== this.lastBody) {
            this.lastBody = body;
            const blocks = body.split(/\r?\n\r?\n/);
            for (const block of blocks) {
              if (!block.trim()) continue;
              let eventType = "message";
              const dataLines: string[] = [];
              for (const line of block.split(/\r?\n/)) {
                if (line.startsWith("event:")) {
                  eventType = line.slice(6).trim();
                } else if (line.startsWith("data:")) {
                  dataLines.push(line.slice(5).trimStart());
                }
              }
              if (dataLines.length > 0) {
                this.dispatch(eventType, new MessageEvent(eventType, { data: dataLines.join("\n") }));
              }
            }
          }
        } catch {
          if (this.closed) return;
          this.lastBody = null;
          this.readyState = MockBrowserEventSource.CONNECTING;
          this.dispatch("error", new Event("error"));
        }
        this.scheduleNext();
      }
    }

    (window as unknown as { EventSource: typeof MockBrowserEventSource }).EventSource =
      MockBrowserEventSource;
  });

  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api/, "");
    const method = req.method();

    if (path === "/health" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "ok" }),
      });
      return;
    }

    if (path === "/auth/register" && method === "POST") {
      const body = JSON.parse(req.postData() ?? "{}") as { email?: string; username?: string };
      if (body.email) state.email = body.email;
      state.username = body.username?.trim() || null;
      state.cash = "10000.00000000";
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "u-1", email: state.email, username: state.username }),
      });
      return;
    }

    if (path === "/auth/login" && method === "POST") {
      const body = JSON.parse(req.postData() ?? "{}") as { email?: string };
      if (body.email) state.email = body.email;
      state.loggedIn = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "u-1", email: state.email, username: state.username }),
      });
      return;
    }

    if (path === "/auth/logout" && method === "POST") {
      state.loggedIn = false;
      await route.fulfill({ status: 204, body: "" });
      return;
    }

    if (path === "/me" && method === "GET") {
      if (!state.loggedIn) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "NOT_AUTHENTICATED", message: "Giriş yapılmadı." },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "u-1",
          email: state.email,
          username: state.username,
          cash: state.cash,
          available_cash: state.availableCash,
        }),
      });
      return;
    }

    if (path === "/account/deposit" && method === "POST") {
      const idemKey = req.headers()["idempotency-key"] ?? "";
      state.transferKeysSeen.push(idemKey);
      if (state.failFirstDepositWith502 && state.transferKeysSeen.length === 1) {
        await route.fulfill({
          status: 502,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "BAD_GATEWAY", message: "Geçici ağ hatası" } }),
        });
        return;
      }
      const payload = JSON.parse(req.postData() ?? "{}") as { amount: string };
      const next = new Decimal(state.cash).plus(payload.amount).toFixed(8);
      state.cash = next;
      state.availableCash = next;
      state.netDeposits = new Decimal(state.netDeposits).plus(payload.amount).toFixed(8);
      const entry: TransferMock = {
        entry_id: `tr-${state.transfers.length + 1}`,
        kind: "DEPOSIT",
        amount: payload.amount,
        created_at: "2026-12-15T12:00:00.000Z",
      };
      state.transfers.unshift(entry);
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ ...entry, cash_after: state.cash }),
      });
      return;
    }

    if (path === "/account/withdraw" && method === "POST") {
      const payload = JSON.parse(req.postData() ?? "{}") as { amount: string };
      if (new Decimal(payload.amount).gt(state.availableCash)) {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "INSUFFICIENT_FUNDS", message: "Yetersiz kullanılabilir bakiye." },
          }),
        });
        return;
      }
      const next = new Decimal(state.cash).minus(payload.amount).toFixed(8);
      state.cash = next;
      state.availableCash = next;
      state.netDeposits = new Decimal(state.netDeposits).minus(payload.amount).toFixed(8);
      const entry: TransferMock = {
        entry_id: `tr-${state.transfers.length + 1}`,
        kind: "WITHDRAW",
        amount: payload.amount,
        created_at: "2026-12-15T12:01:00.000Z",
      };
      state.transfers.unshift(entry);
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ ...entry, cash_after: state.cash }),
      });
      return;
    }

    if (path === "/account/transfers" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(state.transfers),
      });
      return;
    }

    if (path === "/alerts" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(state.alerts),
      });
      return;
    }

    if (path === "/alerts" && method === "POST") {
      const payload = JSON.parse(req.postData() ?? "{}") as {
        symbol: string;
        direction: "ABOVE" | "BELOW";
        price: string;
      };
      const alert: AlertMock = {
        id: `al-${state.alerts.length + 1}`,
        symbol: payload.symbol,
        direction: payload.direction,
        price: payload.price,
        status: "ACTIVE",
        created_at: "2026-12-15T12:00:00.000Z",
        triggered_at: null,
        triggered_price: null,
      };
      state.alerts.unshift(alert);
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify(alert),
      });
      return;
    }

    if (path === "/alerts/triggered" && method === "DELETE") {
      const before = state.alerts.length;
      state.alerts = state.alerts.filter((a) => a.status !== "TRIGGERED");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ cleared: before - state.alerts.length }),
      });
      return;
    }

    if (path.startsWith("/alerts/") && method === "DELETE") {
      const id = path.replace("/alerts/", "");
      const found = state.alerts.find((a) => a.id === id);
      if (!found) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "ALERT_NOT_FOUND", message: "Alarm bulunamadı." } }),
        });
        return;
      }
      state.alerts = state.alerts.filter((a) => a.id !== id);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ...found, status: "CANCELLED" }),
      });
      return;
    }

    if (path === "/orders" && method === "GET") {
      const requestedStatus = url.searchParams.get("status") ?? "OPEN";
      const filtered = state.openOrders.filter((o) => o.status === requestedStatus);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(filtered),
      });
      return;
    }

    if (path.startsWith("/orders/") && method === "DELETE") {
      const id = path.replace("/orders/", "");
      const found = state.openOrders.find((o) => o.order_id === id);
      if (!found) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "ORDER_NOT_FOUND", message: "Emir bulunamadı." } }),
        });
        return;
      }
      state.openOrders = state.openOrders.filter((o) => o.order_id !== id);
      state.availableCash = state.cash;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ...found, status: "CANCELLED" }),
      });
      return;
    }

    if (path === "/markets" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "100000.00000000",
            ask: "100010.00000000",
            spread: "10.00000000",
            received_at: "2026-10-23T12:00:00.000Z",
            tradeable: state.tradeable,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
          {
            symbol: "ETHUSDT",
            bid: "2500.00000000",
            ask: "2501.00000000",
            spread: "1.00000000",
            received_at: "2026-10-23T12:00:00.000Z",
            tradeable: state.tradeable,
            step_size: "0.00010000",
            min_qty: "0.00010000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
      return;
    }

    if (path === "/stream" && method === "GET") {
      if (state.sseDisconnected) {
        await route.fulfill({
          status: 503,
          headers: { "x-mock-sse-disconnect": "1" },
          body: "",
        });
        return;
      }
      const marketState = state.marketHealthy ? "HEALTHY" : "DOWN";
      const closed = state.tradeable && state.marketHealthy ? [] : ["BTCUSDT", "ETHUSDT"];
      let sseBody =
        `event: market_status\ndata: ${JSON.stringify({ state: marketState, symbols_closed: closed })}\n\n` +
        `event: quote\ndata: ${JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "100000.00000000",
            ask: "100010.00000000",
            received_at: "2026-10-23T12:00:01.000Z",
          },
        ])}\n\n`;

      if (state.sseAlertTriggered) {
        sseBody += `event: alert_triggered\ndata: ${JSON.stringify(state.sseAlertTriggered)}\n\n`;
      }
      if (state.sseOrderUpdated) {
        sseBody += `event: order_updated\ndata: ${JSON.stringify(state.sseOrderUpdated)}\n\n`;
      }

      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        headers: { "Cache-Control": "no-cache" },
        body: sseBody,
      });
      return;
    }

    if (path === "/orders" && method === "POST") {
      const idemKey = req.headers()["idempotency-key"] ?? "";
      state.orderKeysSeen.push(idemKey);

      if (state.failFirstOrderWith502 && state.orderKeysSeen.length === 1) {
        await route.fulfill({
          status: 502,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "BAD_GATEWAY", message: "Geçici ağ hatası" } }),
        });
        return;
      }

      if (state.forceInsufficientFunds422) {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "INSUFFICIENT_FUNDS", message: "Yetersiz bakiye." },
          }),
        });
        return;
      }

      if (state.forceFilterViolationMessage) {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "FILTER_VIOLATION", message: state.forceFilterViolationMessage },
          }),
        });
        return;
      }

      if (idemKey && state.idempotencyRecords.has(idemKey)) {
        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify(state.idempotencyRecords.get(idemKey)),
        });
        return;
      }

      const payload = JSON.parse(req.postData() ?? "{}") as {
        symbol: string;
        side: "BUY" | "SELL";
        type?: "MARKET" | "LIMIT" | "STOP";
        quantity: string;
        limit_price?: string;
        stop_price?: string;
      };

      if (payload.type === "LIMIT" || payload.type === "STOP") {
        const openOrder: OpenOrderMock = {
          order_id: `o-open-${state.openOrders.length + 1}`,
          status: "OPEN",
          type: payload.type,
          side: payload.side,
          symbol: payload.symbol,
          quantity: payload.quantity,
          limit_price: payload.limit_price ?? null,
          stop_price: payload.stop_price ?? null,
          reject_reason: null,
          trade_id: null,
          created_at: "2026-12-15T12:00:00.000Z",
        };
        state.openOrders.unshift(openOrder);
        if (payload.type === "LIMIT" && payload.side === "BUY" && payload.limit_price) {
          const reserve = new Decimal(payload.quantity).mul(payload.limit_price).mul("1.001");
          const avail = new Decimal(state.cash).minus(reserve);
          state.availableCash = avail.gt(0) ? avail.toFixed(8) : "0.00000000";
        }
        if (idemKey) state.idempotencyRecords.set(idemKey, openOrder);
        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify(openOrder),
        });
        return;
      }

      if (payload.side === "BUY") {
        state.cash = "8998.89990000";
        state.availableCash = state.cash;
        state.positions = [
          {
            symbol: payload.symbol,
            quantity: payload.quantity,
            avg_cost: "100110.01000000",
            market_value: "1000.00000000",
            unrealized_pnl: "-1.10010000",
          },
        ];
        state.trades.unshift({
          id: `t-${state.trades.length + 1}`,
          order_id: `o-${state.trades.length + 1}`,
          symbol: payload.symbol,
          side: "BUY",
          quantity: payload.quantity,
          price: "100010.00000000",
          notional: "1000.10000000",
          fee: "1.00010000",
          created_at: "2026-10-23T12:01:00.000Z",
        });

        const responsePayload = {
          order_id: "o-buy-1",
          trade_id: "t-buy-1",
          symbol: payload.symbol,
          side: "BUY",
          fill_price: "100010.00000000",
          quantity: payload.quantity,
          fee: "1.00010000",
          cash_after: state.cash,
        };
        if (idemKey) state.idempotencyRecords.set(idemKey, responsePayload);

        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify(responsePayload),
        });
        return;
      }

      // SELL
      state.cash = "9997.89990000";
      state.availableCash = state.cash;
      state.positions = [];
      state.trades.unshift({
        id: `t-${state.trades.length + 1}`,
        order_id: `o-${state.trades.length + 1}`,
        symbol: payload.symbol,
        side: "SELL",
        quantity: payload.quantity,
        price: "100000.00000000",
        notional: "1000.00000000",
        fee: "1.00000000",
        created_at: "2026-10-23T12:02:00.000Z",
      });

      const sellPayload = {
        order_id: "o-sell-1",
        trade_id: "t-sell-1",
        symbol: payload.symbol,
        side: "SELL",
        fill_price: "100000.00000000",
        quantity: payload.quantity,
        fee: "1.00000000",
        cash_after: state.cash,
      };
      if (idemKey) state.idempotencyRecords.set(idemKey, sellPayload);

      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify(sellPayload),
      });
      return;
    }

    if (path === "/portfolio" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          cash: state.cash,
          equity: state.positions.length > 0 ? "9998.89990000" : state.cash,
          net_deposits: state.netDeposits,
          realized_pnl: "0.00000000",
          unrealized_pnl: state.positions.length > 0 ? "-1.10010000" : "0.00000000",
          valued_at: "2026-10-23T12:01:05.000Z",
          positions: state.positions,
        }),
      });
      return;
    }

    if (path === "/portfolio/history" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          { taken_at: "2026-10-23T11:00:00.000Z", equity: "10000.00000000" },
          { taken_at: "2026-10-23T12:00:00.000Z", equity: "9998.89990000" },
        ]),
      });
      return;
    }

    if (path.startsWith("/markets/") && path.endsWith("/candles") && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            open_time: "2026-10-23T11:58:00.000Z",
            open: "99950.00000000",
            high: "100050.00000000",
            low: "99900.00000000",
            close: "100000.00000000",
          },
          {
            open_time: "2026-10-23T11:59:00.000Z",
            open: "100000.00000000",
            high: "100020.00000000",
            low: "99980.00000000",
            close: "100010.00000000",
          },
        ]),
      });
      return;
    }

    if (path === "/trades" && method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: state.trades,
          next_cursor: null,
        }),
      });
      return;
    }

    await route.continue();
  });
}

test.describe("Sanal Portföy Uçtan Uca (E2E) Test Akışları (Görev 2.11)", () => {
  test("Akış 1: Kayıt -> Giriş -> Başlangıç bakiyesinin (10000.00 USDT) görünmesi", async ({
    page,
  }) => {
    const state = createInitialState();
    await setupMockApi(page, state);

    await page.goto("/register");
    await expect(page.getByRole("heading", { name: "Hesap Oluştur" })).toBeVisible();

    await page.locator("#register-email").fill("ogrenci@ornek.edu.tr");
    await page.locator("#register-password").fill("GucluSifre123");
    await page.locator("#confirm-password").fill("GucluSifre123");
    await page.getByRole("button", { name: "Kayıt Ol" }).click();

    await expect(page).toHaveURL(/\/market$/);
    await expect(page.getByTestId("navbar-user-display")).toHaveText("ogr***@ornek.edu.tr");
    await expect(page.getByText("10,000.00 USDT").first()).toBeVisible();

    // Çıkış yapıp tekrar giriş ekranından giriş doğrulaması
    await page.getByRole("button", { name: "Çıkış Yap" }).click();
    await page.getByRole("link", { name: "Giriş Yap" }).first().click();
    await expect(page).toHaveURL(/\/login$/);

    await page.locator("#email").fill("ogrenci@ornek.edu.tr");
    await page.locator("#password").fill("GucluSifre123");
    await page.getByRole("button", { name: "Giriş Yap" }).click();

    await expect(page).toHaveURL(/\/market$/);
    await expect(page.getByText("Bakiye: 10,000.00 USDT")).toBeVisible();
  });

  test("Akış 2: Canlı fiyat -> BTC alım -> Portföyde görünme -> Satım -> Geçmişte görünme", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market");
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();
    await expect(page.getByText("100,010.00").first()).toBeVisible();

    // 0.01 BTC alım emri
    const qtyInput = page.locator(".order-form input");
    await qtyInput.fill("0.01");
    await expect(page.getByText("Komisyon: 1.0001 USDT")).toBeVisible();
    await page.getByRole("button", { name: "Emri ver" }).click();

    await expect(page.getByText(/Emir gerçekleşti: 0\.01 BTCUSDT/)).toBeVisible();
    await expect(page.getByText("Bakiye: 8,998.90 USDT")).toBeVisible();

    // Portföy ekranında BTC pozisyonunu gör
    await page.getByRole("link", { name: "Portföy", exact: true }).click();
    await expect(page).toHaveURL(/\/portfolio$/);
    await expect(page.getByRole("heading", { name: "Pozisyonlar" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "BTC/USDT", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "0.01", exact: true })).toBeVisible();

    // Piyasa ekranına dönüp 0.01 BTC sat
    await page.getByRole("link", { name: "Piyasa", exact: true }).click();
    await expect(page).toHaveURL(/\/market$/);
    await page.getByRole("button", { name: "Sat", exact: true }).click();
    await page.locator(".order-form input").fill("0.01");
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect(page.getByText(/Emir gerçekleşti: 0\.01 BTCUSDT/)).toBeVisible();

    // Geçmiş sayfasında hem Alış hem Satış işlemini gör
    await page.getByRole("link", { name: "Geçmiş", exact: true }).click();
    await expect(page).toHaveURL(/\/history$/);
    await expect(page.getByRole("cell", { name: "Alış" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Satış" })).toBeVisible();
  });

  test("Akış 3: Yetersiz bakiyeyle alış -> Hata mesajı ve buton kilidi", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market");
    const qtyInput = page.locator(".order-form input");

    // 1) Önizlemede bakiye aşımı (0.5 BTC ~ 50,005 USDT > 10,000 USDT)
    await qtyInput.fill("0.5");
    await expect(page.getByText("Yetersiz bakiye.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeDisabled();

    // 2) Backend 422 INSUFFICIENT_FUNDS döndüğünde Türkçe hata mesajı
    state.forceInsufficientFunds422 = true;
    await qtyInput.fill("0.01");
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect(page.getByText("Yetersiz bakiye.")).toBeVisible();
  });

  test("Akış 4: Cevap kaybolursa aynı Idempotency-Key ile tekrar -> Tek işlem", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    state.failFirstOrderWith502 = true;
    await setupMockApi(page, state);

    await page.goto("/market");
    await page.locator(".order-form input").fill("0.01");
    await page.getByRole("button", { name: "Emri ver" }).click();

    // İlk deneme 502 aldığında "Sonuç kontrol ediliyor..." görünür, ardından aynı anahtarla tamamlanır
    await expect(page.getByText(/Emir gerçekleşti: 0\.01 BTCUSDT/)).toBeVisible({
      timeout: 6000,
    });

    expect(state.orderKeysSeen.length).toBe(2);
    expect(state.orderKeysSeen[0]).toBeTruthy();
    expect(state.orderKeysSeen[0]).toBe(state.orderKeysSeen[1]);
    expect(state.trades.length).toBe(1);
  });

  test("Akış 5: Kesinti / işleme kapalı durumunda emir butonunun kilitlenmesi", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    state.tradeable = false;
    state.marketHealthy = false;
    await setupMockApi(page, state);

    await page.goto("/market");
    await page.locator(".order-form input").fill("0.01");

    await expect(page.getByText(/işlem şu an kapalı|emirler geçici olarak kapalı/i)).toBeVisible();
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeDisabled();
  });

  test("Akış 6 (Gerçek Sunucu - MARKET_SOURCE=replay): Kayıt -> Giriş -> BTC alım -> Geçmişte görünme", async ({
    page,
    request,
  }) => {
    const health = await request.get("http://localhost:8000/health").catch(() => null);
    test.skip(
      !health || !health.ok(),
      "Gerçek backend (localhost:8000) çalışmadığında gerçek sunucu akışı atlanır."
    );

    const uniqueEmail = `e2e_${Date.now()}@ornek.edu.tr`;
    await page.goto("/register");
    await page.locator("#register-email").fill(uniqueEmail);
    await page.locator("#register-password").fill("GucluSifre123");
    await page.locator("#confirm-password").fill("GucluSifre123");
    await page.getByRole("button", { name: "Kayıt Ol" }).click();

    await expect(page).toHaveURL(/\/market$/);
    await expect(page.getByText(uniqueEmail)).toBeVisible();
    await expect(page.getByText("10,000.00 USDT").first()).toBeVisible();

    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();
    await page.locator(".order-form input").fill("0.01");
    await page.getByRole("button", { name: "Emri ver" }).click();

    await expect(page.getByText(/Emir gerçekleşti: 0\.01 BTCUSDT/)).toBeVisible({
      timeout: 10000,
    });

    await page.getByRole("link", { name: "Geçmiş", exact: true }).click();
    await expect(page).toHaveURL(/\/history$/);
    await expect(page.getByRole("cell", { name: "BTC/USDT" }).first()).toBeVisible();
    await expect(page.getByRole("cell", { name: "Alış" }).first()).toBeVisible();
  });

  test("Akış 7: 375 px mobil genişlikte hiçbir sayfada yatay taşma olmaması (TH6)", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    const state = createInitialState();
    state.positions = [
      {
        symbol: "BTCUSDT",
        quantity: "0.01",
        avg_cost: "100010.00000000",
        market_value: "1000.00000000",
        unrealized_pnl: "-1.10010000",
      },
    ];
    state.trades = [
      {
        id: "t-1",
        order_id: "o-1",
        symbol: "BTCUSDT",
        side: "BUY",
        quantity: "0.01",
        price: "100010.00000000",
        notional: "1000.10000000",
        fee: "1.00010000",
        created_at: "2026-10-23T12:01:00.000Z",
      },
    ];
    await setupMockApi(page, state);

    const assertNoOverflow = async (path: string, expectedHeading: RegExp) => {
      await page.goto(path, { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("heading", { name: expectedHeading }).first()).toBeVisible();
      const metrics = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
      }));
      expect(metrics.scrollWidth, `${path} sayfasında 375 px yatay taşma var`).toBeLessThanOrEqual(
        metrics.innerWidth
      );
    };

    // Giriş öncesi sayfalar
    await assertNoOverflow("/", /Önce stratejini kur/i);
    await assertNoOverflow("/login", /Sanal Portföy/i);
    await assertNoOverflow("/register", /Hesap Oluştur/i);

    // Giriş sonrası sayfalar
    state.loggedIn = true;
    await assertNoOverflow("/market", /Piyasa/i);
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();
    const marketAfterData = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(marketAfterData.scrollWidth, "/market veri sonrası 375 px yatay taşma var").toBeLessThanOrEqual(
      marketAfterData.innerWidth
    );

    await assertNoOverflow("/portfolio", /Portföy/i);
    await expect(page.getByRole("cell", { name: "BTC/USDT", exact: true })).toBeVisible();
    const portfolioAfterData = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(
      portfolioAfterData.scrollWidth,
      "/portfolio veri sonrası 375 px yatay taşma var"
    ).toBeLessThanOrEqual(portfolioAfterData.innerWidth);

    await assertNoOverflow("/history", /Geçmiş/i);
    await expect(page.getByRole("cell", { name: "Alış" })).toBeVisible();
    const historyAfterData = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(
      historyAfterData.scrollWidth,
      "/history veri sonrası 375 px yatay taşma var"
    ).toBeLessThanOrEqual(historyAfterData.innerWidth);
  });

  test("Akış 8 (#90): Piyasa tablosu Alış (ask) ve Satış (bid) sütunları doğru sırada", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    const headers = page.locator(".market-table thead th");
    await expect(headers.nth(1)).toHaveText("Alış (ask)");
    await expect(headers.nth(2)).toHaveText("Satış (bid)");

    const btcRowCells = page.locator(".market-table tbody tr", { hasText: "BTC/USDT" }).locator("td");
    await expect(btcRowCells.nth(1)).toHaveText("100,010.00");
    await expect(btcRowCells.nth(2)).toHaveText("100,000.00");
  });

  test("Akış 9 (#68): İlk /markets tradeable:false iken kilitli başlar, SSE taze fiyat verince açılır", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.route("**/api/markets", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: null,
            ask: null,
            spread: null,
            received_at: null,
            tradeable: false,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
          {
            symbol: "ETHUSDT",
            bid: null,
            ask: null,
            spread: null,
            received_at: null,
            tradeable: false,
            step_size: "0.00010000",
            min_qty: "0.00010000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
    });

    let allowHealthy = false;
    await page.route("**/api/stream", async (route) => {
      const sseBody = !allowHealthy
        ? `event: market_status\ndata: ${JSON.stringify({ state: "DOWN", symbols_closed: ["BTCUSDT", "ETHUSDT"] })}\n\n`
        : `event: market_status\ndata: ${JSON.stringify({ state: "HEALTHY", symbols_closed: [] })}\n\n` +
          `event: quote\ndata: ${JSON.stringify([
            {
              symbol: "BTCUSDT",
              bid: "100000.00000000",
              ask: "100010.00000000",
              received_at: "2026-10-23T12:00:05.000Z",
            },
          ])}\n\n`;

      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        headers: { "Cache-Control": "no-cache" },
        body: sseBody,
      });
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    // 1) Başlangıçta kilitli olduğunu doğrula
    await page.locator(".order-form input").fill("0.01");
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeDisabled();

    // 2) SSE sağlıklı duruma ve taze fiyata geçince sayfa yenilenmeden açılır
    allowHealthy = true;
    await expect(page.getByText("100,010.00").first()).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeEnabled({ timeout: 10000 });
  });

  test("Akış 10 (#68): İlk /markets 503 hatasından sonra tablo yeniden deneme / SSE ile dolar", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    let marketCalls = 0;
    await page.route("**/api/markets", async (route) => {
      marketCalls += 1;
      if (marketCalls <= 2) {
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "SERVICE_UNAVAILABLE", message: "Geçici hata" } }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "100000.00000000",
            ask: "100010.00000000",
            spread: "10.00000000",
            received_at: "2026-10-23T12:00:00.000Z",
            tradeable: true,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
          {
            symbol: "ETHUSDT",
            bid: "2500.00000000",
            ask: "2501.00000000",
            spread: "1.00000000",
            received_at: "2026-10-23T12:00:00.000Z",
            tradeable: true,
            step_size: "0.00010000",
            min_qty: "0.00010000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });

    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("cell", { name: /ETH\/USDT/ })).toBeVisible({ timeout: 10000 });
    await expect.poll(() => marketCalls).toBeGreaterThanOrEqual(3);
  });

  test("Akış 11 (#68): DOWN ve boş symbols_closed durumunda kapalı coin kapalı görünür", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.route("**/api/markets", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "100000.00000000",
            ask: "100010.00000000",
            spread: "10.00000000",
            received_at: "2026-10-23T12:00:00.000Z",
            tradeable: false,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
    });

    await page.route("**/api/stream", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        headers: { "Cache-Control": "no-cache" },
        body: `event: market_status\ndata: ${JSON.stringify({ state: "DOWN", symbols_closed: [] })}\n\n`,
      });
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    const btcRow = page.locator(".market-table tbody tr", { hasText: "BTC/USDT" });
    await expect(btcRow).toBeVisible();
    await expect(btcRow).toContainText("işleme kapalı");
    await page.locator(".order-form input").fill("0.01");
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeDisabled();
  });

  test("Akış 12 (#68/#138): Eşit zaman damgasında backend tradeable:false ve fiyatı SSE kaydını ezer", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    const sameTs = "2026-10-23T12:00:05.000Z";
    await page.route("**/api/stream", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        headers: { "Cache-Control": "no-cache" },
        body:
          `event: quote\ndata: ${JSON.stringify([
            {
              symbol: "BTCUSDT",
              bid: "100000.00000000",
              ask: "100010.00000000",
              received_at: sameTs,
            },
          ])}\n\n`,
      });
    });

    await page.route("**/api/markets", async (route) => {
      await new Promise((r) => setTimeout(r, 300));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "99999.00000000",
            ask: "100009.00000000",
            spread: "10.00000000",
            received_at: sameTs,
            tradeable: false,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
    });

    const marketsDone = page.waitForResponse(
      (res) => res.url().includes("/api/markets") && res.status() === 200
    );
    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await marketsDone;

    const btcRow = page.locator(".market-table tbody tr", { hasText: "BTC/USDT" });
    // SSE gerçekten canlı olmalı; "!isLive -> Bağlantı yok" dalından yanlış pozitif geçmemeli
    await expect(btcRow).not.toContainText("Bağlantı yok");
    await expect(btcRow).toContainText("İşleme kapalı");
    // Eşit zaman damgasında backend satırı (99,999.00) SSE kaydının (100,000.00) üzerine yazmış olmalı
    await expect(btcRow).toContainText("99,999.00");
    await page.locator(".order-form input").fill("0.01");
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeDisabled();
  });

  test("Akış 13 (#127): Fiyat alarmı kur -> SSE alert_triggered -> bildirim görünür ve iptal çalışır", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    // 1) BTC satırındaki zil butonundan alarm kur
    await page.getByRole("button", { name: /BTC fiyat alarmı kur/i }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await dialog.locator("input").fill("100000");
    await dialog.getByRole("button", { name: "Alarmı Kaydet" }).click();

    // Alarmlarım tablosunda görünür
    const alertsSection = page.getByTestId("alerts-section");
    await expect(alertsSection).toContainText("BTC/USDT");
    await expect(alertsSection).toContainText("100,000.00");

    // 2) SSE alert_triggered olayı gelince köşede bildirim kutusu çıkar
    state.sseAlertTriggered = {
      id: "al-1",
      symbol: "BTCUSDT",
      direction: "ABOVE",
      price: "100000.00000000",
      status: "TRIGGERED",
      created_at: "2026-12-15T12:00:00.000Z",
      triggered_at: "2026-12-15T12:05:00.000Z",
      triggered_price: "100012.00000000",
    };
    await expect(page.getByTestId("toast-notification")).toContainText("100,000.00", {
      timeout: 10000,
    });
    await expect(page.getByTestId("toast-notification")).toContainText("100,012.00");

    // 3) İkinci bir alarm kurup iptal butonunu doğrula
    await page.getByRole("button", { name: /ETH fiyat alarmı kur/i }).click();
    const ethDialog = page.getByRole("dialog");
    await ethDialog.locator("input").fill("2400");
    await ethDialog.getByRole("button", { name: "Alarmı Kaydet" }).click();
    await expect(alertsSection).toContainText("ETH/USDT");
    await alertsSection.getByRole("button", { name: "İptal" }).first().click();
    await expect(alertsSection).not.toContainText("ETH/USDT");
  });

  test("Akış 14 (#127): Cüzdan para yatır (502 tekrar deneme dahil) -> bakiye güncellenir, fazla çekme hata verir", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    state.failFirstDepositWith502 = true;
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("button", { name: "Cüzdan" })).toBeVisible();

    // 1) Cüzdanı aç ve 500 USDT yatır (ilk deneme 502 alır, aynı Idempotency-Key ile tekrarlar)
    await page.getByRole("button", { name: "Cüzdan" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Simülasyon — gerçek para değildir.");
    await dialog.locator("input").fill("500");
    await dialog.getByRole("button", { name: "Yatırmayı Onayla" }).click();
    await expect(dialog).toContainText("500.00 USDT yatırıldı", { timeout: 10000 });
    await expect(page.getByText("10,500.00 USDT").first()).toBeVisible();
    expect(state.transferKeysSeen.length).toBe(2);
    expect(state.transferKeysSeen[0]).toBeTruthy();
    expect(state.transferKeysSeen[0]).toBe(state.transferKeysSeen[1]);

    // 2) Bakiyeden fazla çekmeye çalış -> Türkçe hata mesajı
    await dialog.getByRole("button", { name: "Çek", exact: true }).click();
    await dialog.locator("input").fill("99999");
    await dialog.getByRole("button", { name: "Çekmeyi Onayla" }).click();
    await expect(dialog.getByRole("alert")).toContainText("yeterli bakiyeniz yok");
    await dialog.getByRole("button", { name: "Kapat" }).click();

    // 3) Geçmiş -> Para hareketleri sekmesinde tek yatırma kaydı görünür
    await page.getByRole("link", { name: "Geçmiş", exact: true }).click();
    await expect(page).toHaveURL(/\/history$/);
    await page.getByRole("tab", { name: "Para hareketleri" }).click();
    await expect(page.getByRole("cell", { name: "Yatırma" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "500.00" })).toBeVisible();

    // 4) Portföyde Yatırılan (net_deposits) görünür
    await page.getByRole("link", { name: "Portföy", exact: true }).click();
    await expect(page).toHaveURL(/\/portfolio$/);
    await expect(page.getByText("Yatırılan (USDT)")).toBeVisible();
    await expect(page.getByText("10,500.00").first()).toBeVisible();
  });

  test("Akış 15 (#127): Limit emir ver -> Açık emirlerde görünür -> İptal ve SSE order_updated bildirimi", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    // Stop-zarar seçilince Al butonu kilitli olmalı
    await page.getByRole("tab", { name: "Stop-zarar" }).click();
    await expect(page.getByRole("button", { name: "Al", exact: true })).toBeDisabled();

    // Limit sekmesine geçip 0.01 BTC @ 95000 alım emri ver
    await page.getByRole("tab", { name: "Limit" }).click();
    await page.getByRole("button", { name: "Al", exact: true }).click();
    await page.locator("#order-target-price").fill("95000");
    await page.locator("#order-quantity").fill("0.01");
    await page.getByRole("button", { name: "Limit Emri Ver" }).click();

    await expect(page.getByText(/Limit emri oluşturuldu/)).toBeVisible();

    // Açık emirlerim tablosunda görünür
    const openOrdersSection = page.getByTestId("open-orders-section");
    await expect(openOrdersSection).toContainText("BTC/USDT");
    await expect(openOrdersSection).toContainText("95,000.00");

    // İptal butonuna basınca listeden kalkar
    await openOrdersSection.getByRole("button", { name: "İptal" }).click();
    await expect(openOrdersSection).toContainText("Açık emriniz yok.");

    // Yeni limit emir verip SSE order_updated (FILLED) ile listeden kalkış ve bildirimi doğrula
    await page.locator("#order-target-price").fill("94000");
    await page.locator("#order-quantity").fill("0.01");
    await page.getByRole("button", { name: "Limit Emri Ver" }).click();
    await expect(openOrdersSection).toContainText("94,000.00");

    const createdId = state.openOrders[0].order_id;
    state.sseOrderUpdated = {
      ...state.openOrders[0],
      status: "FILLED",
      trade_id: "t-limit-1",
    };
    state.openOrders = state.openOrders.filter((o) => o.order_id !== createdId);

    await expect(page.getByTestId("toast-notification")).toContainText("Limit alım emriniz gerçekleşti", {
      timeout: 10000,
    });
    await expect(openOrdersSection).toContainText("Açık emriniz yok.");
  });

  test("Akış 16 (#138): SSE bağlantısı kopunca rozet yeniden bağlanıyor durumuna geçer, emir kilitlenir ve geri gelince açılır", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    const btcRow = page.locator(".market-table tbody tr", { hasText: "BTC/USDT" });
    const notice = page.locator(".market-notice");
    const submitBtn = page.getByRole("button", { name: "Emri ver" });

    // 1) Başlangıçta canlı ve işlem açık
    await expect(btcRow).toBeVisible();
    await expect(notice).toContainText("Canlı bağlantı aktif");
    await page.locator(".order-form input").fill("0.01");
    await expect(submitBtn).toBeEnabled();

    // 2) SSE akışı kopunca (onerror / CONNECTING) canlı rozeti kalkar ve emir kilitlenir
    state.sseDisconnected = true;
    await expect(notice).toContainText("Yeniden bağlanıyor...");
    await expect(notice).not.toContainText("Canlı bağlantı aktif");
    await expect(btcRow).toContainText("Bağlantı yok — işleme kapalı");
    await expect(submitBtn).toBeDisabled();

    // 3) Akış geri gelince sağlıklı duruma döner ve emir yeniden açılır
    state.sseDisconnected = false;
    await expect(notice).toContainText("Canlı bağlantı aktif");
    await expect(btcRow).not.toContainText("Bağlantı yok");
    await expect(submitBtn).toBeEnabled();
  });

  test("Akış 17 (#73): min_notional altındaki miktarda buton kilitli ve uyarı görünür; sunucu hata mesajı gösterilir", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    const qtyInput = page.locator("#order-quantity");
    const submitBtn = page.getByRole("button", { name: "Emri ver" });

    // 1) step_size (0.00001) üstünde ama min_notional (5 USDT) altında (~2.00 USDT)
    await qtyInput.fill("0.00002");
    await expect(page.getByText("Emir tutarı en az 5 USDT olmalıdır.")).toBeVisible();
    await expect(submitBtn).toBeDisabled();

    // 2) min_notional üstünde (~10.00 USDT) uyarı kalkar ve buton açılır
    await qtyInput.fill("0.0001");
    await expect(page.getByText("Emir tutarı en az 5 USDT olmalıdır.")).toHaveCount(0);
    await expect(submitBtn).toBeEnabled();

    // 3) Backend ayrıntılı FILTER_VIOLATION error.message döndüğünde genel mesaj yerine onu gösterir
    state.forceFilterViolationMessage = "Emir tutarı en az 10 USDT olmalı (sunucu kuralı).";
    await submitBtn.click();
    await expect(
      page.getByText("Emir tutarı en az 10 USDT olmalı (sunucu kuralı).")
    ).toBeVisible();
  });

  test("Akış 18 (#157): 12 sembol + bilinmeyen sembol listelenir, dar ekranda taşmaz, DOGE al-sat ve portföy seçicisi çalışır", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    const twelvePlusUnknown = [
      { symbol: "BTCUSDT", bid: "100000.00000000", ask: "100010.00000000", spread: "10.00000000", step_size: "0.00001000", min_qty: "0.00001000", min_notional: "5.00000000" },
      { symbol: "ETHUSDT", bid: "2500.00000000", ask: "2501.00000000", spread: "1.00000000", step_size: "0.00010000", min_qty: "0.00010000", min_notional: "5.00000000" },
      { symbol: "BNBUSDT", bid: "600.00000000", ask: "600.50000000", spread: "0.50000000", step_size: "0.00100000", min_qty: "0.00100000", min_notional: "5.00000000" },
      { symbol: "XRPUSDT", bid: "2.10000000", ask: "2.10100000", spread: "0.00100000", step_size: "0.10000000", min_qty: "0.10000000", min_notional: "5.00000000" },
      { symbol: "SOLUSDT", bid: "180.00000000", ask: "180.10000000", spread: "0.10000000", step_size: "0.00100000", min_qty: "0.00100000", min_notional: "5.00000000" },
      { symbol: "DOGEUSDT", bid: "0.15000000", ask: "0.15010000", spread: "0.00010000", step_size: "1.00000000", min_qty: "1.00000000", min_notional: "1.00000000" },
      { symbol: "TRXUSDT", bid: "0.24000000", ask: "0.24020000", spread: "0.00020000", step_size: "0.10000000", min_qty: "0.10000000", min_notional: "5.00000000" },
      { symbol: "ADAUSDT", bid: "0.75000000", ask: "0.75050000", spread: "0.00050000", step_size: "0.10000000", min_qty: "0.10000000", min_notional: "5.00000000" },
      { symbol: "LINKUSDT", bid: "18.50000000", ask: "18.52000000", spread: "0.02000000", step_size: "0.01000000", min_qty: "0.01000000", min_notional: "5.00000000" },
      { symbol: "LTCUSDT", bid: "95.00000000", ask: "95.10000000", spread: "0.10000000", step_size: "0.00100000", min_qty: "0.00100000", min_notional: "5.00000000" },
      { symbol: "AVAXUSDT", bid: "32.10000000", ask: "32.15000000", spread: "0.05000000", step_size: "0.01000000", min_qty: "0.01000000", min_notional: "5.00000000" },
      { symbol: "NEARUSDT", bid: "4.80000000", ask: "4.80500000", spread: "0.00500000", step_size: "0.10000000", min_qty: "0.10000000", min_notional: "5.00000000" },
      { symbol: "PEPEUSDT", bid: "0.01000000", ask: "0.02000000", spread: "0.01000000", step_size: "1.00000000", min_qty: "1.00000000", min_notional: "1.00000000" },
    ].map((row) => ({
      ...row,
      received_at: "2026-10-23T12:00:00.000Z",
      tradeable: true,
      fee_rate: "0.00100000",
    }));

    await page.route("**/api/markets", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(twelvePlusUnknown),
      });
    });

    await page.route("**/api/orders", async (route) => {
      if (route.request().method() !== "POST") {
        await route.fallback();
        return;
      }
      const payload = JSON.parse(route.request().postData() ?? "{}") as {
        symbol: string;
        side: "BUY" | "SELL";
        quantity: string;
      };
      const fillPrice = payload.side === "BUY" ? "0.15010000" : "0.15000000";
      const fee = payload.side === "BUY" ? "0.01501000" : "0.01500000";
      const cashAfter = payload.side === "BUY" ? "9984.97499000" : "9999.95999000";
      if (payload.side === "BUY") {
        state.positions = [
          {
            symbol: payload.symbol,
            quantity: payload.quantity,
            avg_cost: "0.15025010",
            market_value: "15.00000000",
            unrealized_pnl: "-0.02501000",
          },
        ];
      } else {
        state.positions = [];
      }
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          order_id: `o-doge-${payload.side.toLowerCase()}`,
          trade_id: `t-doge-${payload.side.toLowerCase()}`,
          symbol: payload.symbol,
          side: payload.side,
          fill_price: fillPrice,
          quantity: payload.quantity,
          fee,
          cash_after: cashAfter,
        }),
      });
    });

    // 1) 12 sembol + bilinmeyen sembolün listelenmesi ve 375 px dar ekranda taşmama kontrolü
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /DOGE\/USDT/ })).toBeVisible();
    await expect(page.getByRole("cell", { name: /NEAR\/USDT/ })).toBeVisible();
    // Bilinmeyen sembolde ekran bozulmaz, adı yerine sembol kodu gösterilir
    const pepeRow = page.locator(".market-table tbody tr", { hasText: "PEPE/USDT" });
    await expect(pepeRow).toContainText("PEPEUSDT");

    const mobileMetrics = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(mobileMetrics.scrollWidth).toBeLessThanOrEqual(mobileMetrics.innerWidth);

    // 2) Arama kutusuyla DOGE'u bul, alım ve satım yap (önizleme + sonuç tutarlı)
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.locator("#market-search").fill("doge");
    await expect(page.locator(".market-table-column .market-table tbody tr")).toHaveCount(1);
    await page.locator(".market-table-column .market-table tbody tr", { hasText: "DOGE/USDT" }).click();
    await expect(page.getByRole("heading", { name: "DOGE/USDT emri" })).toBeVisible();

    await page.locator("#order-quantity").fill("100");
    await expect(page.getByText("Komisyon: 0.0150 USDT")).toBeVisible();
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect(page.getByText(/Emir gerçekleşti: 100 DOGEUSDT @ 0\.15010 USDT/)).toBeVisible();

    await page.getByRole("button", { name: "Sat", exact: true }).click();
    await page.locator("#order-quantity").fill("100");
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect(page.getByText(/Emir gerçekleşti: 100 DOGEUSDT @ 0\.15000 USDT/)).toBeVisible();

    // 3) Portföy mum grafiği seçicisi /markets'ten dinamik 12+ sembolü yükler
    await page.getByRole("link", { name: "Portföy", exact: true }).click();
    await expect(page).toHaveURL(/\/portfolio$/);
    const options = page.locator("select.select-input option");
    await expect(options).toHaveCount(13);
    await expect(page.locator("select.select-input")).toContainText("DOGE/USDT");
    await expect(page.locator("select.select-input")).toContainText("NEAR/USDT");
  });

  test("Akış 19 (#160): Sat sekmesinde eldeki miktar ve En fazla, koyu modal inputu, 1440 px tek satır header ve sağa hizalı sayısal sütunlar", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const state = createInitialState();
    state.loggedIn = true;
    state.availableCash = "8598.60000000"; // 1,401.40 USDT açık emirde ayrılmış
    state.positions = [
      {
        symbol: "BTCUSDT",
        quantity: "0.50000000",
        avg_cost: "99000.00000000",
        market_value: "50000.00000000",
        unrealized_pnl: "500.00000000",
      },
    ];
    await setupMockApi(page, state);

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    // 1) Header 1440 px'te ayrılmış bakiye ile bile tek satırda kalır
    const navHeight = await page.locator("nav.navbar-inner").evaluate((el) => el.getBoundingClientRect().height);
    expect(navHeight).toBeLessThanOrEqual(72);

    // 2) Sayısal sütun sağa hizalı
    const askAlign = await page
      .locator(".market-table-column .market-table tbody tr")
      .first()
      .locator("td")
      .nth(1)
      .evaluate((el) => getComputedStyle(el).textAlign);
    expect(askAlign).toBe("right");

    // 3) Sat sekmesinde "Elinizde: 0.5 BTC" görünür, En fazla çalışır ve fazlası butonu kilitler
    await page.getByRole("button", { name: "Sat", exact: true }).click();
    const sellMeta = page.getByTestId("sell-available-balance");
    await expect(sellMeta).toContainText("Elinizde: 0.5 BTC");

    await sellMeta.getByRole("button", { name: "En fazla" }).click();
    await expect(page.locator("#order-quantity")).toHaveValue("0.50000");
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeEnabled();

    await page.locator("#order-quantity").fill("0.6");
    await expect(page.getByText("Yetersiz coin bakiyesi.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeDisabled();

    // 4) Cüzdan modalındaki input koyu temaya uygundur (beyaz değil)
    await page.getByRole("button", { name: "Cüzdan" }).click();
    const modalInput = page.getByRole("dialog").locator("input").first();
    const inputBg = await modalInput.evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(inputBg).not.toBe("rgb(255, 255, 255)");
    await page.getByRole("dialog").getByRole("button", { name: "Kapat" }).click();
  });

  test("Akış 20 (#160): /portfolio gecikmeli veya hatalı döndüğünde Sat sekmesi kilitlenmez, dust bakiyede En fazla gizlenir", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    // 1) /portfolio 500 hatası döndüğünde Sat sekmesi "Elinizde: —" gösterir ve emir backend'e gidebilir
    let sellOrderSent = false;
    await page.route("**/api/portfolio", async (route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "INTERNAL_ERROR", message: "Portfolio gecici hata" } }),
      });
    });
    await page.route("**/api/orders", async (route) => {
      if (route.request().method() === "POST") {
        sellOrderSent = true;
        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify({
            order_id: "o-sell-fallback",
            trade_id: "t-sell-fallback",
            symbol: "BTCUSDT",
            side: "SELL",
            fill_price: "100000.00000000",
            quantity: "0.01000000",
            fee: "1.00000000",
            cash_after: "10999.00000000",
          }),
        });
        return;
      }
      await route.fallback();
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();

    await page.getByRole("button", { name: "Sat", exact: true }).click();
    const sellMeta = page.getByTestId("sell-available-balance");
    await expect(sellMeta).toContainText("Elinizde: —");
    await expect(sellMeta.getByRole("button", { name: "En fazla" })).toHaveCount(0);

    await page.locator("#order-quantity").fill("0.01");
    await expect(page.getByText("Yetersiz coin bakiyesi.")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Emri ver" })).toBeEnabled();
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect.poll(() => sellOrderSent).toBe(true);

    // 2) Elde step_size (0.00001) altında kırıntı (0.000004 BTC) varsa En fazla gizlenir
    await page.unroute("**/api/portfolio");
    await page.route("**/api/portfolio", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          cash: "10000.00000000",
          equity: "10000.40000000",
          realized_pnl: "0.00000000",
          unrealized_pnl: "0.00000000",
          valued_at: "2026-12-16T12:00:00.000Z",
          positions: [
            {
              symbol: "BTCUSDT",
              quantity: "0.00000400",
              avg_cost: "100000.00000000",
              market_value: "0.40000000",
              unrealized_pnl: "0.00000000",
            },
          ],
        }),
      });
    });

    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.getByRole("cell", { name: /BTC\/USDT/ })).toBeVisible();
    await page.getByRole("button", { name: "Sat", exact: true }).click();
    await expect(page.getByTestId("sell-available-balance")).toContainText("0.000004 BTC");
    await expect(page.getByTestId("sell-available-balance").getByRole("button", { name: "En fazla" })).toHaveCount(0);
  });

  test("Akış 21 (#161): 100 USDT tutar ile MARKET alım (quote_amount) ve AL/SAT %25-100 butonları", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    state.positions = [
      {
        symbol: "BTCUSDT",
        quantity: "0.50000000",
        avg_cost: "99000.00000000",
        market_value: "50000.00000000",
        unrealized_pnl: "500.00000000",
      },
    ];
    state.openOrders = [
      {
        order_id: "o-open-sell-1",
        status: "OPEN",
        type: "LIMIT",
        side: "SELL",
        symbol: "BTCUSDT",
        quantity: "0.10000000",
        limit_price: "110000.00000000",
        stop_price: null,
        reject_reason: null,
        trade_id: null,
        created_at: "2026-12-16T10:00:00.000Z",
      },
    ];
    await setupMockApi(page, state);

    let capturedBody: Record<string, unknown> | null = null;
    await page.route("**/api/orders", async (route) => {
      if (route.request().method() !== "POST") {
        await route.fallback();
        return;
      }
      const payload = JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>;
      capturedBody = payload;
      const ask = new Decimal("100010.00000000");
      const qty = new Decimal("0.00099000");
      const notional = qty.mul(ask);
      const fee = notional.mul("0.001");
      const total = notional.plus(fee);
      expect(total.lte(new Decimal("100"))).toBe(true);
      const cashAfter = new Decimal(state.cash).minus(total).toFixed(8);
      state.cash = cashAfter;
      state.availableCash = cashAfter;
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          order_id: "o-quote-1",
          trade_id: "t-quote-1",
          symbol: "BTCUSDT",
          side: "BUY",
          fill_price: ask.toFixed(8),
          quantity: qty.toFixed(8),
          fee: fee.toFixed(8),
          cash_after: cashAfter,
        }),
      });
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(
      page.locator(".market-table-column .market-table tbody tr", { hasText: "BTC/USDT" })
    ).toBeVisible();

    // 1) Tutar (USDT) moduna geç; min_notional (3 USDT) kilitli, 20000 USDT bakiye aşımı kilitli
    await page.getByTestId("input-mode-toggle").getByRole("tab", { name: "Tutar (USDT)" }).click();
    const quoteInput = page.locator("#order-quote-amount");
    const submitBtn = page.getByRole("button", { name: "Emri ver" });

    await quoteInput.fill("3");
    await expect(page.getByText("Emir tutarı en az 5 USDT olmalıdır.")).toBeVisible();
    await expect(submitBtn).toBeDisabled();

    await quoteInput.fill("20000");
    await expect(page.getByText("Yetersiz bakiye.")).toBeVisible();
    await expect(submitBtn).toBeDisabled();

    // 2) AL'da %25 ve %100 butonları kullanılabilir bakiyenin doğru yüzdesini doldurur
    const pctGroup = page.getByTestId("percent-buttons");
    await pctGroup.getByRole("button", { name: "%25" }).click();
    await expect(quoteInput).toHaveValue("2500.00");
    await pctGroup.getByRole("button", { name: "%100" }).click();
    await expect(quoteInput).toHaveValue("10000.00");
    await expect(submitBtn).toBeEnabled();

    // 3) 100 USDT ile alım gönder -> payload'da quantity olmadan quote_amount: "100" gider
    await quoteInput.fill("100");
    await expect(page.getByText("Tahmini miktar: 0.00099 BTC")).toBeVisible();
    await submitBtn.click();
    await expect(page.getByText(/Emir gerçekleşti: 0\.00099 BTCUSDT/)).toBeVisible();

    expect(capturedBody).not.toBeNull();
    expect(capturedBody!.quote_amount).toBe("100");
    expect(capturedBody!.quantity).toBeUndefined();

    // 4) SAT sekmesinde açık satış rezervi (0.1 BTC) düşülerek 0.4 BTC üzerinden %50 ve %100 çalışır
    await page.getByRole("button", { name: "Sat", exact: true }).click();
    await expect(page.getByTestId("sell-available-balance")).toContainText("Elinizde: 0.4 BTC");
    await pctGroup.getByRole("button", { name: "%50" }).click();
    await expect(page.locator("#order-quantity")).toHaveValue("0.20000");
    await pctGroup.getByRole("button", { name: "%100" }).click();
    await expect(page.locator("#order-quantity")).toHaveValue("0.40000");
    await expect(submitBtn).toBeEnabled();
  });

  test("Akış 22 (#175): /me 503 hatasında oturum düşmez, 401'de çıkış yapar; SSE CLOSED olunca otomatik yeniden bağlanır", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    await setupMockApi(page, state);

    let meMode: "ok" | "503" | "401" = "ok";
    await page.route("**/api/me", async (route) => {
      if (meMode === "503") {
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "SERVICE_UNAVAILABLE", message: "Geçici hata" } }),
        });
        return;
      }
      if (meMode === "401") {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "NOT_AUTHENTICATED", message: "Oturum doldu" } }),
        });
        return;
      }
      await route.fallback();
    });

    let streamClosed = false;
    await page.route("**/api/stream", async (route) => {
      if (streamClosed) {
        await route.fulfill({
          status: 503,
          headers: {
            "x-mock-sse-disconnect": "1",
            "x-mock-sse-closed": "1",
          },
          body: "",
        });
        return;
      }
      await route.fallback();
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.getByText(/Veri durumu: Canlı bağlantı aktif/)).toBeVisible();
    await expect(page.getByTestId("navbar-user-display")).toHaveText("tes***@example.com");

    // 1) SSE CLOSED durumuna düşer -> "Bağlantı hatası" gösterir; sunucu dönünce sayfa yenilemeden otomatik yeniden bağlanır
    streamClosed = true;
    await expect(page.getByText(/Veri durumu: Bağlantı hatası/)).toBeVisible({ timeout: 5000 });
    streamClosed = false;
    await expect(page.getByText(/Veri durumu: Canlı bağlantı aktif/)).toBeVisible({ timeout: 10000 });

    // 2) Emir sonrası refreshMe -> /me 503 dönünce kullanıcı oturumda kalır (login'e atılmaz)
    meMode = "503";
    await page.locator("#order-quantity").fill("0.01");
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect(page.getByText(/Emir gerçekleşti: 0\.01 BTCUSDT/)).toBeVisible();
    await expect(page).toHaveURL(/\/market$/);
    await expect(page.getByTestId("navbar-user-display")).toHaveText("tes***@example.com");

    // 3) /me 401 dönünce kullanıcı oturumdan düşer (artık /market'te değil, Giriş Yap görünür)
    meMode = "401";
    await page.locator("#order-quantity").fill("0.01");
    await page.getByRole("button", { name: "Emri ver" }).click();
    await expect(page).not.toHaveURL(/\/market$/, { timeout: 10000 });
    await expect(page.getByTestId("navbar-user-display")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Giriş Yap" })).toBeVisible();
  });

  test("Akış 23 (#178): 12 Parite, 768-1200px EN butonu, 0,01 virgüllü emir ve DOGE grafik basamağı", async ({
    page,
  }) => {
    const state = createInitialState();
    await setupMockApi(page, state);

    // 1) Karşılama sayfası TR ve EN'de 12 Parite / 12 Pairs yazar ve 768-1200px aralığında EN butonu taşmaz
    for (const width of [768, 900, 1024, 1199, 1200]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto("/", { waitUntil: "domcontentloaded" });
      await expect(page.getByText("12 Parite")).toBeVisible();
      await expect(page.getByText("5 Parite")).toHaveCount(0);

      const enBtn = page.getByRole("button", { name: "EN", exact: true });
      await expect(enBtn).toBeVisible();
      const box = await enBtn.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      expect(scrollWidth).toBeLessThanOrEqual(width + 1);
    }

    await page.getByRole("button", { name: "EN", exact: true }).click();
    await expect(page.getByText("12 Pairs")).toBeVisible();
    await expect(page.getByText("5 Pairs")).toHaveCount(0);
    await page.getByRole("button", { name: "TR", exact: true }).click();

    // 2) Market: geçersiz girişte uyarı görünür; 0,01 ile önizleme ve emir gönderimi çalışır
    state.loggedIn = true;
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.route("**/api/markets", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "100000.00000000",
            ask: "100010.00000000",
            spread: "10.00000000",
            received_at: "2026-12-16T12:00:00.000Z",
            tradeable: true,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
          {
            symbol: "DOGEUSDT",
            bid: "0.04280000",
            ask: "0.04285000",
            spread: "0.00005000",
            received_at: "2026-12-16T12:00:00.000Z",
            tradeable: true,
            step_size: "1.00000000",
            min_qty: "1.00000000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.locator(".market-table-column .market-table tbody tr", { hasText: "BTC/USDT" })).toBeVisible();

    const qtyInput = page.locator("#order-quantity");
    const submitBtn = page.getByRole("button", { name: "Emri ver" });

    await qtyInput.fill("abc");
    await expect(page.getByText(/Geçerli bir pozitif sayı girin/)).toBeVisible();
    await expect(submitBtn).toBeDisabled();

    await qtyInput.fill("0,01");
    await expect(page.locator(".order-preview")).toContainText("Miktar: 0.01000");
    await expect(page.locator(".order-preview")).toContainText("1,001.10 USDT");
    await expect(submitBtn).toBeEnabled();
    await submitBtn.click();
    await expect(page.getByText(/Emir gerçekleşti: 0\.01 BTCUSDT/)).toBeVisible();

    // 3) Portföy: DOGE mum grafiği fiyat ekseni en az 5 basamakla (precision=5) kurulur
    await page.route("**/api/markets/DOGEUSDT/candles*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            open_time: "2026-12-16T11:00:00.000Z",
            open: "0.04281",
            high: "0.04289",
            low: "0.04278",
            close: "0.04285",
            volume: "10000",
          },
        ]),
      });
    });

    await page.goto("/portfolio", { waitUntil: "domcontentloaded" });
    const select = page.locator("select.select-input");
    await expect(select).toBeEnabled();
    await select.selectOption("DOGEUSDT");
    await expect(page.getByTestId("candlestick-chart")).toHaveAttribute("data-price-precision", "5");
  });

  test("Akış 24 (#185): Üst bar kullanıcı adı/maskeli e-posta, şifre gücü, EN çeviri ve toast konumu", async ({
    page,
  }) => {
    const state = createInitialState();
    await setupMockApi(page, state);

    // 1) Kayıt formunda şifre gücü ipucu ve zayıf şifre engeli + kullanıcı adıyla kayıt
    await page.goto("/register", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("password-strength-hint")).toBeVisible();
    await page.locator("#register-username").fill("trader_185");
    await page.locator("#register-email").fill("ardakirat@gmail.com");
    await page.locator("#register-password").fill("12345678");
    await page.locator("#confirm-password").fill("12345678");
    await page.getByRole("button", { name: "Kayıt Ol" }).click();
    await expect(page.getByRole("alert")).toContainText("bir harf");

    await page.locator("#register-password").fill("GucluSifre123");
    await page.locator("#confirm-password").fill("GucluSifre123");
    await page.getByRole("button", { name: "Kayıt Ol" }).click();
    await expect(page).toHaveURL(/\/market$/);
    await expect(page.getByTestId("navbar-user-display")).toHaveText("trader_185");
    await expect(page.getByText("ardakirat@gmail.com")).toHaveCount(0);

    // 2) Toast bildirimi sağ altta görünür ve sayfa başlığı/alt başlığının üstüne binmez
    state.sseAlertTriggered = {
      id: "a-toast-185",
      symbol: "BTCUSDT",
      direction: "ABOVE",
      price: "100000.00000000",
      status: "TRIGGERED",
      created_at: "2026-12-17T09:00:00.000Z",
      triggered_at: "2026-12-17T09:00:05.000Z",
      triggered_price: "100010.00000000",
    };
    const toast = page.getByTestId("toast-notification").first();
    await expect(toast).toBeVisible({ timeout: 10000 });
    const headingBox = await page.locator(".market-heading").boundingBox();
    const toastBox = await toast.boundingBox();
    expect(headingBox).not.toBeNull();
    expect(toastBox).not.toBeNull();
    expect(toastBox!.y).toBeGreaterThanOrEqual(headingBox!.y + headingBox!.height);

    // 3) EN modda Portföy pasta grafiğinde "Nakit (USDT)" değil "Cash (USDT)" görünür
    await page.getByRole("button", { name: "EN", exact: true }).click();
    await page.goto("/portfolio", { waitUntil: "domcontentloaded" });
    await expect(page.locator(".portfolio-alloc-legend")).toContainText("Cash (USDT)");
    await expect(page.locator(".portfolio-alloc-legend")).not.toContainText("Nakit (USDT)");

    // 4) EN modda Geçmiş API hatası Türkçe değil İngilizce görünür
    await page.route("**/api/trades*", async (route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "INTERNAL_ERROR" } }),
      });
    });
    await page.goto("/history", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("Failed to load trade history.")).toBeVisible();
    await expect(page.getByText("İşlem geçmişi alınamadı.")).toHaveCount(0);
  });

  test("Akış 25 (#179): Landing SSS akordeonu (aria-controls/TR-EN) ve çoklu SOL ikonunda benzersiz SVG gradient ID", async ({
    page,
  }) => {
    const state = createInitialState();
    await setupMockApi(page, state);

    // 1) Karşılama sayfasında SSS akordeonu aç-kapa + aria-controls + TR/EN geçişi
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "Sıkça Sorulan Sorular" })).toBeVisible();

    const firstTrigger = page.locator("#landing-faq-trigger-0");
    await expect(firstTrigger).toHaveAttribute("aria-expanded", "false");
    await expect(firstTrigger).toHaveAttribute("aria-controls", "landing-faq-panel-0");
    await expect(page.locator("#landing-faq-panel-0")).toHaveCount(0);

    await firstTrigger.click();
    await expect(firstTrigger).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#landing-faq-panel-0")).toBeVisible();
    await expect(page.locator("#landing-faq-panel-0")).toContainText("10,000 USDT");

    // EN moduna geçince SSS başlığı ve açık panel İngilizce olur
    await page.getByRole("button", { name: "EN", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Frequently Asked Questions" })).toBeVisible();
    await expect(page.locator("#landing-faq-panel-0")).toContainText("virtual balance");

    // Tekrar tıklayınca kapanır
    await firstTrigger.click();
    await expect(firstTrigger).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("#landing-faq-panel-0")).toHaveCount(0);
    await page.getByRole("button", { name: "TR", exact: true }).click();

    // 2) Piyasa, Açık Emirler ve Alarmlar aynı anda SOLUSDT gösterdiğinde DOM'da duplicate gradient ID oluşmaz
    state.loggedIn = true;
    state.openOrders = [
      {
        order_id: "o-sol-1",
        status: "OPEN",
        type: "LIMIT",
        side: "BUY",
        symbol: "SOLUSDT",
        quantity: "1.00000000",
        limit_price: "120.00000000",
        stop_price: null,
        reject_reason: null,
        trade_id: null,
        created_at: "2026-12-17T08:00:00.000Z",
      },
    ];
    state.alerts = [
      {
        id: "a-sol-1",
        symbol: "SOLUSDT",
        direction: "ABOVE",
        price: "200.00000000",
        status: "ACTIVE",
        created_at: "2026-12-17T08:00:00.000Z",
        triggered_at: null,
        triggered_price: null,
      },
    ];
    await page.route("**/api/markets", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "BTCUSDT",
            bid: "100000.00000000",
            ask: "100010.00000000",
            spread: "10.00000000",
            received_at: "2026-12-17T08:00:00.000Z",
            tradeable: true,
            step_size: "0.00001000",
            min_qty: "0.00001000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
          {
            symbol: "SOLUSDT",
            bid: "150.00000000",
            ask: "150.20000000",
            spread: "0.20000000",
            received_at: "2026-12-17T08:00:00.000Z",
            tradeable: true,
            step_size: "0.01000000",
            min_qty: "0.01000000",
            min_notional: "5.00000000",
            fee_rate: "0.00100000",
          },
        ]),
      });
    });

    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(page.locator(".market-table-column .market-table tbody tr", { hasText: "SOL/USDT" })).toBeVisible();
    await expect(page.getByTestId("open-orders-section")).toContainText("SOL/USDT");
    await expect(page.getByTestId("alerts-section")).toContainText("SOL/USDT");

    const gradientIds = await page.evaluate(() =>
      Array.from(document.querySelectorAll("svg.coin-icon linearGradient[id]")).map((el) => el.id)
    );
    expect(gradientIds.length).toBeGreaterThanOrEqual(3);
    expect(new Set(gradientIds).size).toBe(gradientIds.length);
  });

  test("Akış 26 (#186): Alarm canlı fiyat/uyarı/temizleme, Portföy aralık/ROI/Sat kısayolu ve Emir Geçmişi", async ({
    page,
  }) => {
    const state = createInitialState();
    state.loggedIn = true;
    state.alerts = [
      {
        id: "al-active-1",
        symbol: "BTCUSDT",
        direction: "ABOVE",
        price: "120000.00000000",
        status: "ACTIVE",
        created_at: "2026-12-17T08:00:00.000Z",
        triggered_at: null,
        triggered_price: null,
      },
      {
        id: "al-trig-1",
        symbol: "ETHUSDT",
        direction: "BELOW",
        price: "2600.00000000",
        status: "TRIGGERED",
        created_at: "2026-12-17T08:01:00.000Z",
        triggered_at: "2026-12-17T08:02:00.000Z",
        triggered_price: "2500.00000000",
      },
    ];
    state.positions = [
      {
        symbol: "BTCUSDT",
        quantity: "0.50000000",
        avg_cost: "100000.00000000",
        market_value: "55000.00000000",
        unrealized_pnl: "5000.00000000",
      },
    ];
    state.openOrders = [
      {
        order_id: "o-cancel-1",
        status: "CANCELLED",
        type: "LIMIT",
        side: "BUY",
        symbol: "BTCUSDT",
        quantity: "0.02000000",
        limit_price: "90000.00000000",
        stop_price: null,
        reject_reason: null,
        trade_id: null,
        created_at: "2026-12-17T08:10:00.000Z",
      },
      {
        order_id: "o-reject-1",
        status: "REJECTED",
        type: "STOP",
        side: "SELL",
        symbol: "ETHUSDT",
        quantity: "1.00000000",
        limit_price: null,
        stop_price: "2200.00000000",
        reject_reason: "INSUFFICIENT_POSITION",
        trade_id: null,
        created_at: "2026-12-17T08:15:00.000Z",
      },
    ];
    await setupMockApi(page, state);

    const historyRangesSeen: string[] = [];
    await page.route("**/api/portfolio/history*", async (route) => {
      const u = new URL(route.request().url());
      historyRangesSeen.push(u.searchParams.get("range") ?? "");
      await route.fallback();
    });

    // 1) AlertModal: canlı fiyatı gösterir, boş açılır, ters/eşit hedefte uyarı verir
    await page.goto("/market", { waitUntil: "domcontentloaded" });
    await expect(
      page.locator(".market-table-column .market-table tbody tr", { hasText: "BTC/USDT" })
    ).toBeVisible();
    await page.getByRole("button", { name: /BTC fiyat alarmı kur/i }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByTestId("alert-live-price")).toContainText("100,000.00 USDT");
    await expect(dialog.locator("input")).toHaveValue("");

    await dialog.locator("input").fill("99000");
    await expect(dialog.getByTestId("alert-immediate-warning")).toBeVisible();
    await dialog.locator("input").fill("105000");
    await expect(dialog.getByTestId("alert-immediate-warning")).toHaveCount(0);
    await dialog.getByRole("button", { name: "Kapat" }).click();

    // 2) Tetiklenen alarmları Temizle butonu yalnızca TRIGGERED olanı temizler, ACTIVE kalır
    const alertsSection = page.getByTestId("alerts-section");
    await expect(alertsSection).toContainText("ETH/USDT");
    await alertsSection.getByTestId("clear-triggered-alerts-btn").click();
    await expect(alertsSection).not.toContainText("ETH/USDT");
    await expect(alertsSection).toContainText("BTC/USDT");

    // 3) Portföy: 1s/1g/7g/30g seçici çalışır, pozisyonda % ROI görünür, Sat kısayolu Market'i Sat sekmesinde açar
    await page.goto("/portfolio", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("position-roi-BTCUSDT")).toHaveText("+10.00%");
    const rangeGroup = page.getByTestId("equity-range-selector");
    await rangeGroup.getByRole("button", { name: "7g" }).click();
    await expect.poll(() => historyRangesSeen.includes("7d")).toBe(true);
    await rangeGroup.getByRole("button", { name: "1s" }).click();
    await expect.poll(() => historyRangesSeen.includes("1h")).toBe(true);

    await page.getByRole("link", { name: "Sat", exact: true }).click();
    await expect(page).toHaveURL(/\/market\?symbol=BTCUSDT&side=SELL/);
    await expect(page.getByRole("button", { name: "Sat", exact: true })).toHaveClass(/active-sell/);

    // 4) Geçmiş -> Emir Geçmişi sekmesinde iptal edilen ve reddedilen emirler görünür
    await page.goto("/history", { waitUntil: "domcontentloaded" });
    await page.getByTestId("orders-history-tab").click();
    const orderTable = page.getByTestId("order-history-table");
    await expect(orderTable).toContainText("BTC/USDT");
    await expect(orderTable).toContainText("İptal edildi");
    await expect(orderTable).toContainText("ETH/USDT");
    await expect(orderTable).toContainText("Reddedildi");
    await expect(orderTable).toContainText("Elinde bu kadar coin yok.");
  });
});
