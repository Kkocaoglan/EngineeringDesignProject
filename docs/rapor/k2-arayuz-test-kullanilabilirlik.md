# K2 · Arayüz mimarisi, canlı akış, doğrulama ve kullanılabilirlik

Yazan: Hatice Nur Keleş (K2). Rehber 2.1–2.15 (`#98`). Bu bölümdeki her iddianın kanıtı ilgili dosya, test ya da kabul kaydıdır.

## 1. Arayüz mimarisi ve ekranlar

Önyüz React 19, TypeScript ve Vite ile tek sayfa uygulaması (SPA) olarak geliştirilmiştir (`frontend/src/App.tsx`). Tüm API istekleri oturum çereziyle (`credentials: "include"`) `frontend/src/api/client.ts` üzerinden yürütülür; arayüzde Türkçe ve İngilizce dil seçimi (`frontend/src/context/LanguageContext.tsx`) ile özel `SP` logosu ve sekme ikonu (`frontend/public/logo.png`, `favicon.png`, PR #118) bulunur.

| Ekran | Yol | Sorumluluk |
|---|---|---|
| **Karşılama** | `/` | Ürün özeti, giriş/kayıt yönlendirmesi (`Landing.tsx`, #64) |
| **Giriş** | `/login` | E-posta/şifre ile oturum açma, Türkçe hata kodları (`Login.tsx`, #40) |
| **Kayıt** | `/register` | Yeni hesap ve 10.000 USDT başlangıç bakiyesiyle giriş (`Register.tsx`, #40) |
| **Piyasa** | `/market` | Canlı tablo, piyasa/limit/stop-zarar emri, açık emirler ve fiyat alarmları (`Market.tsx`) |
| **Portföy** | `/portfolio` | Nakit, yatırılan (`net_deposits`), toplam değer, kâr/zarar, pozisyonlar ve grafikler (`Portfolio.tsx`) |
| **Geçmiş** | `/history` | Gerçekleşen işlemler (imleçli sayfalama) ve para hareketleri (`DEPOSIT`/`WITHDRAW`) sekmeleri (`History.tsx`) |

Üst gezinti çubuğunda (`frontend/src/components/Navbar.tsx`) iki sabit güvenlik/şeffaflık bandı yer alır:
- Her sayfada görünen sabit uyarı bandı: *"Sanal bakiye — Gerçek para ve varlık yoktur — Yatırım tavsiyesi değildir. Veri kaynağı: Binance."*
- `MARKET_SOURCE` canlı değilken (`replay` veya `random`) otomatik açılan turuncu uyarı bandı (`data-testid="replay-banner"`, PR #60): `REPLAY — kayıtlı veri, canlı değil.` ya da `SİMÜLASYON — rastgele fiyat, canlı değil.`
- İnternetsiz geliştirme/demo için rastgele yürüyüş sağlayıcısı `RandomWalkProvider` da K2 tarafından eklenmiştir (`backend/app/market/random_walk.py`, PR #63).

## 2. Canlı veri akışı (tek SSE bağlantısı) ve kesinti deneyimi

Tarayıcı sekmesi başına tek bir paylaşılan `EventSource("/api/stream", { withCredentials: true })` bağlantısı tutulur (`frontend/src/hooks/useLiveStream.ts`, PR #134). `Navbar`, `Market`, `Portfolio` ve `LiveNotifications` aynı akışa abone olur; oturum değiştiğinde `syncStreamAuth` bağlantıyı tazeler.

- **Taşınan olaylar:** `quote`, `market_status`, `portfolio_updated`, `alert_triggered` ve `order_updated`.
- **Kesinti ve bayat fiyat koruması:** `market_status` olayı `DOWN` geldiğinde veya ilgili sembol `symbols_closed` listesinde yer aldığında `isCoinClosed` (`frontend/src/utils/marketState.ts`) satırı kilitler ve piyasa emri butonunu devre dışı bırakır (#60, #68 / PR #116). İlk `/api/markets` isteği `5xx`/ağ hatasında artan aralıkla (`2s, 4s, 8s, 30s`) ve `AbortController` ile tekrar denenir; `401/403` cevabında durur.
- **SSE kopma ve `tradeable` düzeltmesi (`#138` / PR #150):** `es.onerror` artık `CONNECTING` durumunda da `hasMarketStatus`'u sıfırlayıp rozeti `"Yeniden bağlanıyor..."` (ve `CLOSED` durumunda `"Bağlantı hatası"`) yapar; `applyQuoteUpdates` SSE `quote` geldiğinde mevcut satırın `tradeable` değerini ezmez. `mergeMarketRows` eşit zaman damgasında backend'in `tradeable` bilgisini korur.

Kanıt: `frontend/src/utils/marketState.test.ts`, `frontend/src/hooks/useLiveStream.test.ts` (PR #150), `frontend/e2e/flows.e2e.ts` (Akış 5, 9, 10, 11, 12, 16).

## 3. Para hassasiyeti, emir paneli ve final dönem ekranları

Arayüzde para, miktar, spread, komisyon ve bakiye hesaplarında JavaScript `Number`/kayan noktalı aritmetik kullanılmaz; tüm hesaplamalar `decimal.js` ile yapılır (`frontend/src/utils/format.ts`, `frontend/src/utils/orderPreview.ts`).

- **Piyasa tablosu ve önizleme:** Sütun sırası `Alış (ask)` / `Satış (bid)` olarak düzenlenmiştir (#90 / PR #115); XRP 4, diğer semboller 2 ondalıkla biçimlendirilir. Emir önizlemesi adım büyüklüğüne aşağı yuvarlar, %0,1 komisyonu ve kalan bakiyeyi gösterir; yetersiz bakiye veya adım altı miktarda buton kilitlenir.
- **Idempotent emir ve transfer gönderimi:** Form/modal açılışında, coin/sekme/emir türü değişiminde ve başarılı ya da kesin (4xx) sonuçlanan her gönderimden sonra `crypto.randomUUID()` ile yenilenen `Idempotency-Key`, 5xx ya da 10 sn zaman aşımı durumunda `1s → 2s → 4s` aralıklarla **aynı anahtarla** tekrar denenir; sonuç belirsiz kalırsa (`UNKNOWN_OUTCOME`) anahtar korunur (`Market.tsx`, `WalletModal.tsx`, `client.ts::postIdempotent`), 4xx hatalarda ise Türkçe hata mesajı gösterilir.
- **Final özellik ekranları (#127 / PR #134):**
  - **Limit ve Stop-zarar emirleri:** `Market.tsx` içinde `Piyasa | Limit | Stop-zarar` sekmeleri (`STOP` yalnızca `Sat` yönünde), ayrılmış bakiye uyarısı (`calcReservedCash`), `Açık emirlerim` tablosu ve tek tık iptal.
  - **Fiyat alarmları:** Coin satırlarındaki zil butonundan açılan `AlertModal.tsx`, `Alarmlarım` listesi ve `LiveNotifications.tsx` ile köşede canlı bildirim (toast + izin varsa tarayıcı bildirimi).
  - **Sanal cüzdan:** `Navbar`'dan açılan `WalletModal.tsx` (`Simülasyon — gerçek para değildir.` uyarısı ile idempotent yatır/çek), `History.tsx` içinde `Para hareketleri` sekmesi ve `Portfolio.tsx` içinde `Yatırılan (USDT)` (`net_deposits`) kartı.
- **Grafikler:** `Portfolio.tsx` içinde `lightweight-charts` ile portföy değer eğrisi (`1g / 7g / 30g`) ve `/api/markets` üzerinden dinamik doldurulan 12 coin için mum grafiği sunulur; TradingView Apache 2.0 atfı görünürdür (#59, #157).

## 4. Duyarlı tasarım (375 px) ve otomatik doğrulama (`TH5`)

- **375 px mobil düzen (`#65`):** `frontend/src/index.css` içinde tablo yatay kaydırma sarmalayıcıları ve esnek üst menü/kart düzeniyle 6 sayfanın tamamında `375 px` genişlikte `scrollWidth <= innerWidth` sağlanmıştır (`Akış 7`).
- **CI hattı (`.github/workflows/ci.yml`):** Her PR ve `main` itmesinde `npm run lint` (`oxlint`, 0 hata), `npx tsc -b --noEmit`, `npx vitest run`, `npm run build` ve Playwright E2E adımları otomatik çalışır (#91 / PR #117, #74 / PR #137).
- **Test kapsamı:**

| Test Katmanı | Kapsam | Kanıt |
|---|---|---|
| **Vitest birim testleri** | `format`, `orderPreview`, `marketState`, `notifications`, `client`, `useLiveStream` — **51 birim testi** (6 dosya) | `frontend/src/**/*.test.ts`, PR #117, #134, #150 |
| **Playwright E2E (mock'lu, CI'da)** | Kayıt/giriş, al-sat-portföy-geçmiş, yetersiz bakiye, 502 idempotency, kesinti kilidi, 375 px taşma, sütun sırası, canlı açılma/503 tekrar/DOWN/eşit zaman damgası, fiyat alarmı, cüzdan yatır-çek, limit/stop emir ve SSE kopma-toparlanma — **15 mock'lu akış** (Akış 1–5, 7–16) | `frontend/e2e/flows.e2e.ts`, PR #61, #65, #115, #116, #134, #137, #150 |
| **Playwright E2E (gerçek sunucu, yerel)** | `Akış 6` — gerçek backend (`localhost:8000`, `MARKET_SOURCE=replay`) ile kayıt → alım → geçmiş | `frontend/e2e/flows.e2e.ts` |

## 5. Kullanılabilirlik testi özeti (`#92` / `TH6`)

3 ekip dışı katılımcıyla yerel ortamda (`http://localhost:5173`) 4 temel görev (G1 kayıt/giriş ve başlangıç bakiyesi, G2 alım emri, G3 portföy ve kâr/zarar okuma, G4 satım ve geçmiş doğrulama) ile 10 maddelik **SUS (System Usability Scale)** anketi yürütülmüştür (ayrıntılı kayıt: `docs/kabul/2.12-kullanilabilirlik-testi.md`, PR #152).

| Katılımcı | Görev Başarısı | SUS Puanı | Kısa Gözlem |
|---|---:|---:|---|
| Katılımcı 1 | 4 / 4 | 92,5 | Dört görevi yardım almadan tamamladı; arayüzü anlaşılır ve kolay buldu. |
| Katılımcı 2 | 4 / 4 | 80,0 | Dört görevi tamamladı; portföy ve geçmiş bilgilerini kolayca buldu. |
| Katılımcı 3 | 4 / 4 | 85,0 | Akışı düzenli ve portföy özetini olumlu buldu; kısa bir incelemeden sonra Geçmiş sayfasını ve tüm akışı rahatça kullandı. |
| **Toplam / Ortalama** | **12 / 12 (%100)** | **85,83 / 100** | Medyan **85,0** · Aralık **80,0 – 92,5** |

## 6. Bilinen sınırlamalar (K2 alanı)

- **Borsa kurallarının arayüzde sabit olması:** `STEP_SIZES` ve %0,1 komisyon oranı önyüzde sabit tanımlıdır (`frontend/src/utils/orderPreview.ts`); kuralların `/api/markets` cevabından okunması (`#73`), sunucu tarafı `#71` tamamlandığında bağlanacaktır.
- **Kullanılabilirlik örneklemi:** Test `n = 3` katılımcı ve temel 4 görevle yapılmıştır; limit/stop emir ve fiyat alarmı senaryolarını kapsayan daha geniş bir değerlendirme ileri çalışma olarak bırakılmıştır.
- **Bildirim kanalı:** Tarayıcı `Notification` izni verilmediğinde veya desteklenmediğinde tetiklenen alarm/emir bildirimleri yalnızca uygulama içi toast kutusunda gösterilir.
- **CI'da E2E kapsamı:** CI iş akışında 15 mock'lu Playwright akışı çalışır (`--grep-invert "Akış 6"`); gerçek sunucuya karşı `Akış 6` yerel ortamda yürütülür.
- **Erişilebilirlik:** Modal/sekme/uyarı rollerinde temel `aria-*` ve `role` nitelikleri kullanılmış olsa da kapsamlı ekran okuyucu ve tam klavye denetimi henüz yapılmamıştır.
