# 7–8 Dakikalık Demo Senaryosu ve REPLAY B Planı (K2 · #93)

Bu belge, **Kapı 4** ("Demo provası 8 dakikanın altında; demo `v1.0.0` etiketinden ve `seed_demo` ile yapıldı") kabul maddesi için ekip içi dakika dakika sunum akışını ve canlı piyasa bağlantısı kesildiğinde uygulanacak **REPLAY B planını** tanımlar.

---

## 1. Demo Öncesi Hazırlık (Sunumdan 15 Dakika Önce)

Demo, **yerel bilgisayarda** (`http://localhost:5173`) ya da **canlı sunucuda** (`https://<adres>`, bkz. `deploy/README.md`) yapılabilir.

### A) Yerel Kurulum (`localhost`)
```bash
git fetch --tags
git checkout v1.0.0
cp .env.example .env   # .env yoksa oluştur
docker compose up -d --build
docker compose exec backend python -m app.seed_demo
```
- Sağlık kontrolü: `http://localhost:8000/ready` → `200` (`db: ok`, `market: HEALTHY`).
- Mutabakat kontrolü: `docker compose exec backend python -m app.reconcile` → `0 tutarsızlık`.
- Tarayıcıda site mutlaka **`http://localhost:5173`** adresinden açılır (`127.0.0.1` kullanılmaz; CSRF `Origin` koruması `403 BAD_ORIGIN` döner).

### B) Canlı Sunucu (`deploy/README.md`)
```bash
git fetch --tags
git checkout v1.0.0
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.seed_demo
```
- Sağlık kontrolü: `https://<adres>/api/ready` → `200` (`db: ok`, `market: HEALTHY`).
- Mutabakat kontrolü: `docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.reconcile` → `0 tutarsızlık`.
- Tarayıcıda site `https://<adres>` üzerinden açılır.

### C) Demo Hesabı ve Binance Erişim Kontrolü (KRİTİK)
- Hazır demo hesabı (`seed_demo`): `demo@example.com` / `DemoSifre2026` (4 örnek işlem hazır gelir; komut tekrar çalıştırılsa bile yeni işlem üretmez).
- QA sırasında Avast HTTPS taraması (Web Shield) Binance bağlantısını kestiği için, demo ortamında önceden erişim doğrulanır:
  - **Yerel:**
    ```bash
    docker compose exec backend python -c "import urllib.request; print(urllib.request.urlopen('https://data-api.binance.vision/api/v3/ping').status)"
    ```
  - **Canlı:**
    ```bash
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -c "import urllib.request; print(urllib.request.urlopen('https://data-api.binance.vision/api/v3/ping').status)"
    ```
  - Beklenen çıktı: `200`. `200` dönmezse antivirüste `data-api.binance.vision` ve `data-stream.binance.vision` istisna listesine eklenir; buna rağmen erişim yoksa sunuma başlamadan önce doğrudan **Bölüm 3 (REPLAY B Planı)** devreye alınır.

---

## 2. Dakika Dakika Demo Akışı (Hedef Süre: 7 dk 30 sn)

| Zaman | Konuşmacı | Gösterilecek Ekran / Komut | Vurgulanacak Mesajlar |
|---|---|---|---|
| **0:00 – 0:45** | **K2 (Hatice)** | Karşılama ekranı (`/`) ve üst çubuk | Projenin amacı; en üstte sabit **"Sanal bakiye — Gerçek para ve varlık yoktur — Yatırım tavsiyesi değildir. Veri kaynağı: Binance."** bandı; anlık **TR/EN** dil değişimi ve giriş yapılmadan işlem ekranlarına erişilememesi. |
| **0:45 – 2:15** | **K2 (Hatice)** | Giriş (`/login`) → Piyasa (`/market`) | `demo@example.com` ile giriş. Tabloda **12 sembol** (`BTC, ETH, BNB, XRP, SOL, DOGE, TRX, ADA, LINK, LTC, AVAX, NEAR`) için **Alış (ask) / Satış (bid)** canlı akışı (SSE) ve arama kutusu. `0.01 BTC` piyasa alım önizlemesi (`decimal.js` komisyon + toplam) → emri gönderme. Ardından üç yeni özellik: **Cüzdan** (`Simülasyon — gerçek para değildir`, 500 USDT yatırma), **Limit/Stop-zarar** açık emir oluşturma ve iptal, **Fiyat Alarmı** (zil ikonu + bildirim kutusu). |
| **2:15 – 3:30** | **K2 (Hatice)** | Portföy (`/portfolio`) ve Geçmiş (`/history`) | Nakit, toplam değer, yatırılan (`net_deposits`), gerçekleşmiş/gerçekleşmemiş K/Z (tamamı backend'den), varlık dağılımı, 1 günlük portföy değeri çizgi grafiği ve **TradingView Lightweight Charts** mum grafiği. Geçmişte **İşlemler** ve **Para hareketleri** sekmeleri. Kısa 375 px mobil görünüm kontrolü. |
| **3:30 – 5:00** | **K3 (Arda / Mehmet)** | Canlı veri akışı, kesinti & yedekleme | `BinanceProvider` + `QuoteGuard` (5 sn bayatlık sınırı), kopma sonrası mum boşluğu doldurma (`candles`), saniyelik tetikleyici görev (`triggers/engine.py`). Bağlantı kesildiğinde **uydurma fiyat üretilmediği**, emir butonunun kilitlendiği ve `/ready` + `ops/backup.sh` / `ops/restore.sh` akışı. |
| **5:00 – 6:45** | **K1 (Kayahan)** | Terminal (`reconcile`, test & güvenlik) | `NUMERIC(28,8)` + `Decimal` (sıfır float), `SELECT ... FOR UPDATE`, `Idempotency-Key`, 50 paralel alım → tam 3 başarılı işlem testi, `trades`/`cash_entries` append-only trigger'ları. Canlı `reconcile` çıktısı (**0 tutarsızlık**). Argon2id, `httpOnly` çerez, CSRF `Origin`, hız sınırı ve CI (backend + Vitest + Playwright) özeti. |
| **6:45 – 7:30** | **Ortak** | Özet ve kapanış | Bilinen sınırlamalar (tek worker, bellek içi hız sınırı, yalnızca piyasa/limit/stop-zarar, sanal ortam sonuçlarının gerçek piyasaya taşınamayacağı) ve soru-cevaba geçiş. |

---

## 3. B Planı: Canlı Veri Giderse `MARKET_SOURCE=replay` Geçişi

Canlı piyasa verisi sunum öncesinde veya sunum sırasında kesilirse (internet kopması, okul ağı kısıtı, Binance erişim sorunu veya antivirüs engeli) **asla fiyat uydurulmaz ve kaynak sessizce değiştirilmez.** Jüriye açıkça kayıtlı veri moduna geçildiği söylenir ve 30 saniyede şu adımlar uygulanır:

1. `.env` dosyasında veri kaynağı değiştirilir:
   ```env
   MARKET_SOURCE=replay
   ```
2. Yalnızca `backend` konteyneri **ortam değişkenini yeniden okuması için `--force-recreate` ile** yeniden oluşturulur (veritabanı silinmez, `down -v` **asla** kullanılmaz):
   - **Yerel:**
     ```bash
     docker compose up -d --force-recreate backend
     ```
   - **Canlı sunucu:**
     ```bash
     docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate backend
     ```
3. Doğrulama:
   - Tarayıcıda sayfanın en üstünde sabit turuncu **`REPLAY — kayıtlı veri, canlı değil.`** bandı görünür.
   - Sağlık kontrolü (`http://localhost:8000/ready` veya canlıda `https://<adres>/api/ready`) → `200` döner (`market: HEALTHY`).
   - Piyasa tablosu, mum grafiği, alım-satım emirleri, cüzdan, alarmlar ve `reconcile` tamamen internetsiz olarak aynı senaryoyla devam eder.

---

## 4. Demo Prova Kaydı

*(Kapı 4 için ekipçe `v1.0.0` etiketinden yapılacak tam provanın süresi ve notları burada kaydedilir; hedef `< 8:00`.)*

| Prova | Tarih | Etiket / Dal | Mod (`live`/`replay`) | Toplam Süre | Notlar / Düzeltmeler |
|---|---|---|---|---|---|
| Prova 1 | ____ | `v1.0.0` | ____ | ____ dk ____ sn | ____ |
