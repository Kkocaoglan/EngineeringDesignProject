import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { subscribeSharedStream, type SharedStreamState } from "./useLiveStream";

type Listener = (event: Event | MessageEvent) => void;

class MockEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static instances: MockEventSource[] = [];

  readonly CONNECTING = 0;
  readonly OPEN = 1;
  readonly CLOSED = 2;

  readyState = MockEventSource.CONNECTING;
  url: string;
  withCredentials: boolean;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Set<Listener>>();

  constructor(url: string, init?: EventSourceInit) {
    this.url = url;
    this.withCredentials = Boolean(init?.withCredentials);
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: Listener) {
    let set = this.listeners.get(type);
    if (!set) {
      set = new Set();
      this.listeners.set(type, set);
    }
    set.add(listener);
  }

  close() {
    this.readyState = MockEventSource.CLOSED;
  }

  emitOpen() {
    this.readyState = MockEventSource.OPEN;
    this.onopen?.(new Event("open"));
  }

  emitEvent(type: string, data: unknown) {
    const ev = new MessageEvent(type, { data: JSON.stringify(data) });
    const set = this.listeners.get(type);
    if (set) {
      for (const fn of set) fn(ev);
    }
  }

  emitError(nextReadyState: number) {
    this.readyState = nextReadyState;
    this.onerror?.(new Event("error"));
  }
}

describe("useLiveStream / subscribeSharedStream (#138)", () => {
  const originalEventSource = globalThis.EventSource;
  let unsubscribe: (() => void) | null = null;

  beforeEach(() => {
    MockEventSource.instances = [];
    globalThis.EventSource = MockEventSource as unknown as typeof EventSource;
  });

  afterEach(() => {
    unsubscribe?.();
    unsubscribe = null;
    globalThis.EventSource = originalEventSource;
  });

  it("HEALTHY sonrası CONNECTING durumundaki onerror hasMarketStatus'u sıfırlar ve Yeniden bağlanıyor... gösterir", () => {
    const states: SharedStreamState[] = [];
    unsubscribe = subscribeSharedStream({
      onStateChange: (next) => states.push(next),
    });

    const es = MockEventSource.instances[0];
    expect(es).toBeDefined();

    es.emitOpen();
    es.emitEvent("market_status", { state: "HEALTHY", symbols_closed: [] });
    expect(states.at(-1)).toMatchObject({
      status: "Canlı bağlantı aktif",
      hasMarketStatus: true,
    });

    // Tarayıcı kopunca readyState CONNECTING iken onerror tetikler
    es.emitError(MockEventSource.CONNECTING);
    expect(states.at(-1)).toMatchObject({
      status: "Yeniden bağlanıyor...",
      hasMarketStatus: false,
    });

    // Yeniden bağlanınca onopen tek başına hasMarketStatus'u true yapmaz, market_status bekler
    es.emitOpen();
    expect(states.at(-1)).toMatchObject({
      status: "Canlı bağlantı aktif",
      hasMarketStatus: false,
    });

    es.emitEvent("market_status", { state: "HEALTHY", symbols_closed: [] });
    expect(states.at(-1)).toMatchObject({
      status: "Canlı bağlantı aktif",
      hasMarketStatus: true,
    });
  });

  it("CLOSED durumundaki onerror Bağlantı hatası ve hasMarketStatus:false yazar", () => {
    const states: SharedStreamState[] = [];
    unsubscribe = subscribeSharedStream({
      onStateChange: (next) => states.push(next),
    });

    const es = MockEventSource.instances[0];
    es.emitOpen();
    es.emitEvent("market_status", { state: "HEALTHY", symbols_closed: [] });

    es.emitError(MockEventSource.CLOSED);
    expect(states.at(-1)).toMatchObject({
      status: "Bağlantı hatası",
      hasMarketStatus: false,
    });
  });
});
