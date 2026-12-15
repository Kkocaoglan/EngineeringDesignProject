# K3 Rapor Bölümü — Piyasa Verisi, Değerleme ve Bilinen Sınırlamalar

> **Sorumlu:** K3 — Piyasa & Değerleme (`jomenay` / Mehmet Arda Kırat)  
> **İlgili issue:** #98 · **Kapsam:** Veri kaynağı, tazelik/kesinti davranışı, değerleme & gerçekleşme modeli, ölçümler ve bilinen sınırlamalar.

---

## 1. Veri Kaynağı ve Akış Mimarisi

Sistem canlı piyasa fiyatlarını Binance'ın API anahtarı gerektirmeyen açık piyasa uçlarından alır (`docs/spike-binance.md`, PR #35):

- **REST (`https://data-api.binance.vision`):**
  - Açılışta `GET /api/v3/exchangeInfo` ile 5 sembolün (`BTCUSDT`, `ETHUSDT`, `BNBUSDT`, `XRPUSDT`, `SOLUSDT`) borsa filtreleri (`stepSize`, `minQty`, `minNotional`) okunur ve `assets` tablosuna yazılır (`backend/app/market/exchange_info.py`, PR #36).
  - Açılışta ve yeniden bağlanmalarda `GET /api/v3/klines` ile sembol başına son 300 adet 1 dakikalık (`1m`) mum çekilir (`backend/app/market/candles.py`, PR #66, PR #114).
- **WebSocket (`wss://data-stream.binance.vision`):**
  - Tüm semboller için **tek combined stream** açılır: `/stream?streams=btcusdt@bookTicker/...` (`backend/app/market/binance.py`, PR #37, #38) ve mum grafiği için `/stream?streams=btcusdt@kline_1m/...` (`BinanceKlineStream`, PR #66, #114).
  - Kopuşlarda üstel bekleme (`1, 2, 4, … maks 30 sn` + rastgele jitter) ve `ping_interval=5s`, `ping_timeout=5s` ile yarı-açık (half-open TCP) bağlantılar algılanıp otomatik yeniden bağlanılır.
  - Yeniden bağlanmada kaçan mum dakikaları mevcut geçmiş kırpılmadan arka planda REST `klines` ile doldurulur; REST sırasında gelen canlı açık dakika kareleri ezilmez (`preserve_live`, PR #114).
- **Zaman damgası kararı (`docs/spike-binance.md`):** Binance `bookTicker` mesajı zaman alanı içermediği için tazelik sunucunun mesajı aldığı UTC zamanı (`received_at`) ile ölçülür; tüm testlerde `Clock` protokolü üzerinden `FakeClock` kullanılır (`backend/app/market/clock.py`, PR #62).
- **B Planı — İnternetsiz ve Demo Modları:**
  - `MARKET_SOURCE=replay`: Gerçek kayıtlardan oluşan `backend/tests/fixtures/quotes_sample.jsonl` dosyasını (`scripts/record_quotes.py`, PR #39) gerçek zamanlı hızda oynatır (`ReplayProvider`, PR #62, #109).
  - `MARKET_SOURCE=random`: Rastgele yürüyüş sağlayıcısı — canlı/demo modda tohumsuz, testlerde sabit tohumla (`seed`) deterministik çalışır (`RandomWalkProvider`, PR #63).
  - **Otomatik failover yok (`docs/adr/0004-failover-yok.md`, PR #111):** Canlı modda bağlantı koptuğunda sistem asla sessizce `replay`/`random` moduna düşmez veya fiyat uydurmaz; emirler `409 QUOTE_STALE` ile kapatılır. Kaynak değişikliği yalnızca `.env` üzerinden elle yapılır ve SSE `market_status.source` alanında açıkça yayınlanır.

---

## 2. Tazelik Bekçisi (`QuoteGuard`), SSE ve Hazırlık / Yedekleme

- **`QuoteGuard` (`backend/app/market/guard.py`, PR #54):** K1 ↔ K3 sözleşmesini (`backend/app/orders/quotes.py`) uygular:
  - Bir sembolün son fiyatı `QUOTE_STALE_SECONDS` (varsayılan `5 sn`) içindeyse ve veri sağlayıcı bağlıysa `is_tradeable(symbol) == True`.
  - Bağlantı koptuğunda veya hiçbir sembolden taze veri gelmediğinde genel durum `DOWN` olur ve tüm semboller işleme kapanır.
  - Tek bir sembol sakin kalıp bayatlarsa genel durum `HEALTHY` kalır, yalnızca o sembol `symbols_closed` listesine girer ve o sembolde emirler `409 QUOTE_STALE` ile reddedilir.
- **SSE (`GET /stream`, `backend/app/stream/router.py`, PR #38, #54, #58):**
  - `quote`: saniyede 1 kez tüm sembollerin `bid`, `ask`, `received_at` bilgileri (string).
  - `market_status`: açılışta ve durum değiştiğinde `{state, source, symbols_closed}`.
  - `portfolio_updated`: giriş yapmış kullanıcıya saniyede 1 + işlem sonrası anında (`notify_portfolio_updated`).
- **Hazırlık ve Yedekleme (`ops/backup.sh`, `ops/restore.sh`, `GET /ready`, PR #110):**
  - `GET /ready`: PostgreSQL `SELECT 1` (2 sn zaman aşımı; erişilemezse `503`) + piyasa durumu (`HEALTHY|DOWN`, `symbols_open`).
  - `ops/backup.sh`: `pg_dump -Fc`, `umask 077`, son 7 yedek saklama.
  - `ops/restore.sh`: Arşiv doğrulama → geçici SQL çözümleme (bozuk/kesik yedekte DB ve backend'e dokunulmaz) → tek işlem (`DROP SCHEMA + restore --single-transaction`) → trafik öncesi `python -m app.reconcile` → backend açılışı ve `/ready` doğrulaması (`docs/kabul/3.13-yedek-geri-yukleme.md`).

---

## 3. Gerçekleşme ve Değerleme Modeli

- **Fiyat ve yön kuralı:** Piyasa alımları (`BUY`) `ask` fiyatından, satışlar (`SELL`) `bid` fiyatından gerçekleşir; komisyon `FEE_RATE` (varsayılan `%0.1`) ile hesaplanır. Tüm parasal hesaplar `Decimal(str)` ve `NUMERIC(28,8)` üzerinden yapılır; yuvarlama yalnızca `backend/app/money.py` (`q8`, `ROUND_HALF_EVEN`, miktarlarda `stepSize`'a aşağı yuvarlama) içindedir.
- **Portföy değerleme (`backend/app/portfolio/service.py`, PR #57, #113):**
  - `avg_cost = cost_basis / quantity`
  - `market_value = quantity × bid`
  - `unrealized_pnl = market_value − cost_basis`
  - `equity = cash + Σ market_value`
  - `build_portfolio` nakit, gerçekleşmiş K/Z toplamı ve açık pozisyonları **tek bir CTE SQL sorgusunda** okur (`PR #113`, `test_portfolio_consistent_read.py`); böylece eşzamanlı bir işlem sırasında `cash` ile `positions` arasında tutarsız okuma oluşmaz.
- **Portföy geçmişi (`backend/app/portfolio/snapshots.py`, PR #77):**
  - Arka plan görevi dakikada bir `portfolio_snapshots` tablosuna kayıt alır; fiyatı bayat veya eksik olan dakikalarda değer uydurmaz, o dakikayı atlar.
  - `GET /portfolio/history?range=1h|1d|7d|30d`: uzun aralıklarda (`7d` için **10 dakikalık**, `30d` için **1 saatlik** kovalar) PostgreSQL `date_bin` + `ROW_NUMBER()` ile kova başına en güncel örneği döner.
- **10 Senaryolu Para Doğruluk Testi (Kapı 4 ★, PR #112):** `backend/tests/fixtures/scenarios.csv` ve `backend/tests/test_money_scenarios.py` ile ağırlıklı ortalama maliyet, kısmi/tam satış, `stepSize` yuvarlaması, küçük miktar hassasiyeti ve `reconcile` sıfır tutarsızlık doğrulaması her CI koşusunda çalışır.

---

## 4. Ölçüm Sonuçları (Gecikme ve Kesinti)

### 4.1 Canlı Fiyat Gecikmesi (10 Dakika / 600.92 sn)

- **Ölçüm penceresi (UTC):** `2026-12-15T11:12:22Z` → `2026-12-15T11:22:23Z` (600 SSE `quote` olayı, 3.000 fiyat örneği, 60 adet `GET /markets` ölçümü, kesintisiz `HEALTHY` / `source: "live"`).
- **Ayrıntılı kayıt:** `docs/kabul/3.15-gecikme-ve-kesinti-olcumu.md` · **Betik:** `scripts/measure_latency.py` (PR #132)

| Metrik / Sembol | Örnek | En İyi (ms) | Ortalama (ms) | p50 (ms) | p95 (ms) | p99 (ms) | En Kötü (ms) | >5 sn Aşım |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Genel (5 sembol toplamı)** | 3000 | 0.0 | **178.7** | 71.9 | 708.6 | 1238.1 | **2808.1** | **0** |
| `BTCUSDT` fiyat yaşı | 600 | 0.0 | 44.2 | 23.5 | 150.2 | 289.0 | 729.2 | 0 |
| `ETHUSDT` fiyat yaşı | 600 | 0.7 | 69.5 | 38.2 | 235.3 | 437.8 | 652.6 | 0 |
| `BNBUSDT` fiyat yaşı | 600 | 0.7 | 211.2 | 135.6 | 700.8 | 922.8 | 1116.4 | 0 |
| `SOLUSDT` fiyat yaşı | 600 | 0.4 | 271.5 | 153.0 | 911.8 | 1537.3 | 2656.1 | 0 |
| `XRPUSDT` fiyat yaşı | 600 | 0.7 | 297.1 | 159.4 | 1060.3 | 1508.5 | 2808.1 | 0 |
| SSE `quote` teslim aralığı | 599 | 968.0 | 1000.9 | 1000.0 | 1016.0 | 1016.0 | 1032.0 | - |
| `GET /markets` HTTP yanıtı | 60 | 0.0 | 12.5 | 15.0 | 31.0 | 32.0 | 32.0 | - |

### 4.2 Gerçek Docker Ağ Kesintisi ve Toparlanma Ölçümü

- **Ayrıntılı kayıt:** `docs/kabul/3.12-replay-ve-kesinti-testi.md` · **Betik:** `scripts/outage_test.py` (PR #109)

| Aşama | Gözlenen Sonuç |
|---|---|
| Kesinti öncesi | `POST /orders` → `201 Created`, SSE `market_status` = `HEALTHY` (`source: "live"`) |
| `docker network disconnect` | **`5.38 sn`** içinde emirler `409 QUOTE_STALE` ile kapandı, `trades` satır sayısı değişmedi, SSE `market_status` = `DOWN` |
| `docker network connect` | **`15.48 sn`** içinde otomatik yeniden bağlanıp emirler tekrar `201 Created` ile açıldı, SSE `market_status` = `HEALTHY` |

---

## 5. Bilinen Sınırlamalar (K3 Alanı)

- **Tek süreç içi bellek durumu:** `QuoteStore`, `CandleStore` ve SSE abonelikleri süreç içi bellekte tutulur. Proje mimarisi gereği tek worker (`uvicorn --workers 1`) ile tutarlıdır; yatay ölçekleme (çoklu worker/pod) gerekirse paylaşımlı bir pub/sub katmanı gerekir.
- **Mum geçmişi kalıcılığı:** 1 dakikalık mumlar (`CandleStore`) veritabanına yazılmaz, bellekte en fazla 500 mum tutulur. Canlı modda yeniden başlatmada Binance REST `klines` ile son 300 dakika anında geri yüklenir; `replay`/`random` modlarında ise mumlar uygulama açıldıktan sonra akan fiyatlardan birikir.
- **`bookTicker` kaynaklı gecikme ölçümü:** Binance `bookTicker` mesajında borsa çıkış zamanı bulunmadığı için `received_at` sunucu alım anıdır; ölçülen fiyat yaşı sunucuya ulaştıktan sonraki işleme + SSE dağıtım + sakin semboller arası boşluk süresini kapsar.
- **Tek borsa ve otomatik failover yok (`ADR 0004`):** Binance veri akışı uzun süre erişilemez olursa canlı işlem kapalı kalır; demo veya internetsiz çalışma için `.env` üzerinden elle `MARKET_SOURCE=replay` veya `random` seçilip backend yeniden başlatılır.
- **Tek kademe derinlik (L1):** Emir derinliği ve değerleme yalnızca en iyi alış/satış (`bid`/`ask` + miktarları) üzerinden yapılır; çok kademeli emir defteri (L2) kayması (slippage) modellenmez.
- **Portföy geçmişinde bayat dakikalarda boşluk:** Fiyat bayatken anlık görüntü yazılmadığı için kesinti süreleri grafikte boşluk olarak görünür (uydurma değer üretilmez).
