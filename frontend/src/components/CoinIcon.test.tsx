import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CoinIcon } from "./CoinIcon";

const KNOWN_SYMBOLS = [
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

describe("CoinIcon (çevrimdışı SVG coin logoları)", () => {
  it("bilinen 12 sembolün tamamı için aria-hidden satır içi SVG üretir", () => {
    for (const symbol of KNOWN_SYMBOLS) {
      const html = renderToStaticMarkup(<CoinIcon symbol={symbol} size={24} />);
      expect(html).toContain("<svg");
      expect(html).toContain('class="coin-icon"');
      expect(html).toContain('aria-hidden="true"');
      expect(html).toContain('width="24"');
      expect(html).not.toContain("<text");
    }
  });

  it("bilinmeyen sembollerde ilk 3 harflik rozet yedeğini gösterir", () => {
    const html = renderToStaticMarkup(<CoinIcon symbol="PEPEUSDT" />);
    expect(html).toContain("<svg");
    expect(html).toContain(">PEP</text>");
  });

  it("aynı ağaçta birden fazla SOL ikonu çizildiğinde benzersiz linearGradient id üretir", () => {
    const html = renderToStaticMarkup(
      <div>
        <CoinIcon symbol="SOLUSDT" />
        <CoinIcon symbol="SOLUSDT" />
        <CoinIcon symbol="SOLUSDT" />
      </div>
    );
    const ids = [...html.matchAll(/<linearGradient id="([^"]+)"/g)].map((m) => m[1]);
    expect(ids).toHaveLength(3);
    expect(new Set(ids).size).toBe(3);
    for (const id of ids) {
      expect(html).toContain(`url(#${id})`);
    }
  });
});
