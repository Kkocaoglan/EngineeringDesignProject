# K3 Final Rapor Bölümleri — Piyasa Verisi, Değerleme, Ölçümler ve Sınırlamalar

> **Sorumlu:** K3 — Piyasa Verisi ve Değerleme (`jomenay` / Mehmet Arda Kırat, 2023556054)  
> **İlgili issue:** #98 · **Taslak eşleşmesi:** Final rapor taslağındaki K3 bölümleri (`2.7`, `2.8`, `3.8`, `4.4`, `4.5`, `5.2 K3 sınırlamaları`, `Yazarlar Hakkında — K3 paragrafı`, `Ek Kaynaklar` ve `TH4` K3 kurulum süresi).  
> **Birleştirme notu (K2 için):** Aşağıdaki her alt başlık, final rapor taslağındaki sarı yönergelere birebir uyumlu, akademik rapor dilinde (`yapılmıştır` kipi) ve doğrudan ilgili başlığın altına aktarılacak biçimde hazırlanmıştır. K1 bölümlerine dokunulmamıştır.

---

## 2.7. Gerçek Zamanlı Piyasa Verisinin İletimi ve Değerleme

Web tabanlı gerçek zamanlı uygulamalarda iki temel akış protokolü öne çıkmaktadır: çift yönlü (full-duplex) düşük gecikmeli iletişim sağlayan WebSocket (Fette ve Melnikov, 2011; Iovescu ve Tudose, 2024) ve olağan HTTP üzerinden sunucudan istemciye tek yönlü olay akışı ile yerleşik otomatik yeniden bağlanma sunan Server-Sent Events (SSE) (WHATWG, t.y.-a; Iovescu ve Tudose, 2024). Katagiri vd. (2026), istemciden sunucuya komutların REST API ile, sunucudan istemciye canlı durum güncellemelerinin ise SSE ile taşındığı hibrit mimarinin, tarayıcının yerleşik yeniden bağlanma mekanizması sayesinde karmaşık uygulama katmanı kurtarma kodu gerektirmeden yüksek dayanıklılık sunduğunu göstermiştir. Projemizde de bu ayrım benimsenmiştir: dış borsa veri kaynağından yüksek frekanslı fiyat ve mum akışı için Binance'in herkese açık `bookTicker` ve `kline_1m` WebSocket akışları ile sembol filtrelerini dönen `exchangeInfo` REST uç noktası kullanılmış (Binance, t.y.-a), sunucudan tarayıcıya tek yönlü canlı fiyat, portföy ve bildirim dağıtımı ise SSE (`/stream`) üzerinden yürütülmüştür.

Dağıtık sistemlerde ağ kesintileri ve düğümler arası saat kaymaları kaçınılmazdır (Kleppmann ve Riccomini, 2026). Bu nedenle sistem, gelen piyasa verisinin yaşını kendi sunucu saatiyle ölçmekte ve veri bayatladığında ya da bağlantı koptuğunda uydurma fiyat üretmek yerine işlemi hemen reddederek "hızlı başarısız ol" (fail-fast) kararlılık desenini uygulamaktadır (Nygard, 2018). Kopan WebSocket bağlantıları yeniden kurulurken borsa bağlantı sınırlarını aşmamak ve eşzamanlı yeniden deneme yığılmalarını önlemek amacıyla bekleme süresi üstel olarak artırılmakta ve rastgele sapma (jitter) eklenmektedir (Brooker, 2019).

Açık pozisyonlar anlık piyasa fiyatıyla değerlenmektedir (mark-to-market). IFRS 13, gerçeğe uygun değeri bir varlığın olağan bir işlemde satılması hâlinde alınacak çıkış fiyatı olarak tanımlamakta ve varlıklar için alış fiyatının (bid) kullanılmasına izin vermektedir (IFRS Foundation, 2011). Elindeki varlığı hemen satmak isteyen kullanıcı en iyi alış fiyatından işlem göreceğinden portföy değerlemesi orta fiyat yerine ihtiyatlı seçenek olan `bid` fiyatıyla yapılmıştır; böylece kâğıt üzerindeki kâr, alış-satış farkı (spread) kadar olduğundan yüksek gösterilmemiştir.

---

## 2.8. Fiyat Alarmları ve Bildirimler

Fiyat alarmı, kullanıcının ekranı kesintisiz izlemeden belirlediği fiyat eşiğinden haberdar olmasını sağlamakta ve Nielsen'in (2024) sistem durumunun görünürlüğü ilkesini desteklemektedir. Projemizde alarm koşulu tarayıcıda değil sunucu tarafında değerlendirilmektedir. Bu tasarım üç nedene dayanmaktadır: (1) tarayıcı sekmesi kapalı ya da arka planda olsa dahi eşik geçildiğinde tetiklenme kaçırılmamaktadır; (2) fiyat tazeliği denetimi tek merkezde (`QuoteGuard`) uygulanarak bayat fiyatla yanlış tetiklenme engellenmektedir (Bölüm 2.7); (3) aynı sunucu tetikleyicisi hem fiyat alarmlarını hem de açık limit ve stop-zarar emirlerini ortak tazelik kuralıyla işleyerek tutarlı davranış üretmektedir.

Tetiklenen alarm veritabanında satır kilidiyle yalnızca bir kez `TRIGGERED` durumuna geçirilmekte ve mevcut SSE bağlantısı üzerinden (`alert_triggered` olayı) yalnızca sahibine iletilmektedir (WHATWG, t.y.-a). İstemci tarafında kullanıcı açıkça izin verdiğinde bildirim, tarayıcının Notifications API'si aracılığıyla işletim sisteminin bildirim alanında da gösterilmektedir (WHATWG, t.y.-b); izin verilmediğinde veya tarayıcı desteklemediğinde bildirim uygulama içi anlık uyarı (toast) olarak sunulmaktadır.

---

## 3.8. Piyasa Verisi Alt Sistemi, Fiyat Tazeliği ve Portföy

**Bağdaştırıcı, borsa kuralları ve 5 saniye tazelik eşiği.** Piyasa verisi alt sistemi, API anahtarı gerektirmeyen Binance açık piyasa uçlarını kullanmaktadır (`docs/spike-binance.md`, PR #35). Sunucu açılışında `GET /api/v3/exchangeInfo` çağrısıyla tanımlı beş sembolün (`BTCUSDT`, `ETHUSDT`, `BNBUSDT`, `XRPUSDT`, `SOLUSDT`) fiyat adımı (`tickSize`), miktar adımı (`stepSize`), minimum miktar (`minQty`) ve minimum tutar (`minNotional`) kuralları okunarak `assets` tablosuna işlenmektedir (`backend/app/market/exchange_info.py`, PR #36). `GET /markets` uç noktası her sembolün son fiyat ve işlem durumuna ek olarak bu borsa kurallarını (`assets` kaydı yoksa `null`) ve aktif `fee_rate` oranını metin biçiminde dönmektedir (PR #162 / #71). Binance `bookTicker` bağdaştırıcısı tanımlı sembollerin birleşik WebSocket akışına tek bağlantı açmakta; her mesaj `Decimal(str(...))` ile `Quote` nesnesine dönüştürülmekte, bozuk ya da mantıksız kareler (`bid > ask`, sıfır veya sonlu olmayan değer) atılmaktadır (Ek A.2, PR #37). Bağlantı koptuğunda bekleme süresi 1 saniyeden başlayıp 30 saniyeye kadar katlanmakta ve en fazla %10 (≤ 1 sn) rastgele sapma eklenmektedir; ayrıca `ping_interval=5s` ve `ping_timeout=5s` ayarlarıyla yarı-açık (half-open) TCP kopuşları hızla tespit edilmektedir (PR #38, #109). `bookTicker` mesajı borsa çıkış zamanı içermediğinden tazelik, `Clock` soyutlaması (testlerde `FakeClock`) üzerinden sunucunun mesajı aldığı UTC zamanıyla (`received_at`) ölçülmektedir. Kaydedilen 10 dakikalık gerçek Binance fikstüründe (`quotes_sample.jsonl`, 2.383 mesaj, PR #39) ardışık iki güncelleme arasındaki 99. yüzdelik aralık hareketli çiftlerde (`BNBUSDT`, `ETHUSDT`, `BTCUSDT`) 1,69–2,32 sn, daha sakin çiftlerde (`SOLUSDT`, `XRPUSDT`) 3,96–4,71 sn (birleşik akışta tüm sembollerin aynı anda sessiz kaldığı en uzun aralık 1,00 sn) olarak ölçülmüştür. Bu nedenle seçilen 5 saniyelik eşik (`QUOTE_STALE_SECONDS=5`), olağan piyasa dalgalanmalarında gereksiz reddi önlerken gerçek kesintide bayat fiyatla işlemi hızla durdurmaktadır.

**Mum geçmişi ve kopma sonrası boşluk doldurma.** Grafik verileri için açılışta `GET /api/v3/klines` ile sembol başına son 300 adet 1 dakikalık (`1m`) mum bellek içi `CandleStore` yapısına (sembol başına en fazla 500 mum) yüklenmekte ve canlı güncellemeler birleşik `kline_1m` WebSocket akışından alınmaktadır (`backend/app/market/candles.py`, `GET /markets/{symbol}/candles?limit=300`, PR #66). WebSocket akışı kopup yeniden bağlandığında arada kaçan dakikalar, mevcut mum geçmişi kırpılmadan arka planda REST `klines` çağrısıyla doldurulmakta ve REST yanıtı beklenirken gelen daha güncel açık dakika WebSocket kareleri korunmaktadır (`preserve_live`, PR #114 / #72). `replay` ve `random` kiplerinde ise `QuoteStore` güncelleme dinleyicisi üzerinden akan fiyatlardan 1 dakikalık mumlar anlık olarak biriktirilmektedir (PR #114).

**`QuoteGuard`, yeniden oynatma ve otomatik geçiş yasağı.** Birleşik akışta sakin bir sembole birkaç saniye güncelleme gelmemesi bağlantının koptuğu anlamına gelmediğinden `QuoteGuard`, genel bağlantı durumunu (`HEALTHY | DOWN`) ve sembol bazlı tazeliği ayrı izlemektedir; yalnızca bayatlayan sembol `symbols_closed` listesine alınarak işleme kapatılmaktadır (Ek A.3, PR #54). `get_tradeable_quote(symbol)` çağrısında bağlantı kopuksa ya da sembol bayatsa `QuoteStale` (HTTP 409) fırlatılmakta; durum değişiklikleri `GET /stream` üzerinden `market_status` olayıyla anında yayınlanmaktadır (PR #54, #109). İnternetsiz çalışma ve sunum B planı için `MARKET_SOURCE=replay` kipinde `ReplayProvider` kayıtlı fikstürü gerçek zamanlı hızda başa sararak oynatmakta (PR #62, #109), `MARKET_SOURCE=random` kipinde ise `RandomWalkProvider` ondalık rastgele yürüyüş fiyatları üretmektedir (PR #63). Mimari karar gereği canlı kipte bağlantı koptuğunda sistem asla kendiliğinden `replay` ya da `random` kipine geçmemekte (`docs/adr/0004-failover-yok.md`, PR #111); kaynak değişikliği yalnızca `.env` üzerinden elle yapılmakta ve `market_status.source` alanında açıkça bildirilmektedir. Sistem hazırlığı `GET /ready` uç noktasıyla (PostgreSQL `SELECT 1` 2 sn zaman aşımı + piyasa durumu ve açık sembol sayısı; veritabanı erişilemezse HTTP 503) raporlanmaktadır (PR #110).

**Portföy değerleme ve geçmişi.** `GET /portfolio` uç noktası (PR #57), nakit bakiyeyi, gerçekleşmiş kâr/zarar toplamını, dış nakit akışlarını ayırmak için net yatırılan tutarı (`net_deposits = INITIAL + DEPOSIT − WITHDRAW`, PR #136) ve açık pozisyonları tek bir tutarlı CTE SQL sorgusunda okuyarak eşzamanlı işlem anında tutarsız okuma olasılığını ortadan kaldırmıştır (`backend/app/portfolio/service.py`, PR #113 / #97). Her açık pozisyon güncel `bid` fiyatıyla değerlenmektedir (Tablo 3.4, Adım 4). Taze fiyat alınamadığında değerleme bellekteki son bilinen `bid` fiyatıyla yapılmakta ve yanıt bu durumu **`stale: true`** bayrağıyla açıkça bildirmektedir (PR #164 / #70); `409 QUOTE_STALE` yalnızca bellekte ilgili sembol için hiç fiyat bulunmadığında dönmektedir. Giriş yapmış kullanıcıya SSE üzerinden saniyede bir ve her işlem/transfer sonrasında anında `portfolio_updated` olayı gönderilmektedir (PR #58). Portföy değer geçmişi için arka plan görevi dakikada bir `portfolio_snapshots` tablosuna kayıt yazmakta, fiyat bayat ya da eksikse uydurma değer üretmeyip o dakikayı atlamaktadır; `GET /portfolio/history?range=1h|1d|7d|30d` uç noktası uzun aralıklarda (`7d` için 10 dakikalık, `30d` için 1 saatlik kovalar) PostgreSQL `date_bin` ile örnekleme yapmaktadır (PR #77 / #49).

**Fiyat alarmları ve tetikleyici motoru.** Kullanıcılar `POST /alerts`, `GET /alerts` ve `DELETE /alerts/{id}` uç noktalarıyla hesap başına en fazla 20 aktif fiyat alarmı (`ABOVE` / `BELOW`) tanımlayabilmektedir; aktif olmayan alarmın iptal girişimi `409 ALERT_NOT_ACTIVE` ile reddedilerek tetiklenmiş alarm geçmişi korunmaktadır (PR #136 / #126). Arka planda saniyede bir çalışan tetikleyici görevi (`backend/app/triggers/engine.py`, PR #136), her turda yalnızca `QuoteGuard` tarafından taze ve işleme açık bildirilen sembolleri değerlendirmektedir; bayat fiyatta ne alarm ne de açık emir tetiklenmektedir. Koşulu sağlanan alarmlar `SELECT ... FOR UPDATE` kilidiyle tek seferde `TRIGGERED` durumuna geçirilerek yalnızca sahibine SSE `alert_triggered` olayıyla iletilmektedir. Aynı döngü, koşulu sağlanan açık `LIMIT` ve `STOP` emirleri için emir motorundaki `fill_open_order` işlevini çağırmakta ve `FILLED`, `REJECTED` ya da `CANCELLED` geçişlerinde yalnızca emrin sahibine SSE `order_updated` olayı göndermektedir (PR #136, #148).

---

## 4.4. Kesinti, Gecikme ve Yeniden Bağlanma Ölçümleri

Piyasa verisi alt sisteminin gerçek ağ kesintisi ve canlı gecikme davranışı iki bağımsız deneyle ölçülmüştür. Tüm ölçümler `Intel Core i5-14500HX` işlemci, `16 GB RAM` (`15,7 GB` kullanılabilir) ve `Windows 11 Home` işletim sistemli bilgisayarda Docker Compose (`postgres:16` + `uvicorn --workers 1`, `MARKET_SOURCE=live`, `QUOTE_STALE_SECONDS=5`) ortamında yürütülmüştür.

**Gerçek Docker ağ kesintisi testi (`14 Aralık 2026`, `scripts/outage_test.py`, PR #109).** `backend` ile `db` arasına geçici bir `--internal` Docker ağı eklenip yalnızca `backend` konteynerinin dış ağ bağlantısı `docker network disconnect` ile kesilerek Binance erişim kaybı canlandırılmış, ardından `docker network connect` ile ağ geri verilmiştir (`docs/kabul/3.12-replay-ve-kesinti-testi.md`). Kesinti öncesinde `201 Created` dönen piyasa emirleri, bağlantı kesildikten **`5,38 sn`** sonra `409 QUOTE_STALE` ile kapanmış, `trades` tablosunun satır sayısı değişmemiş ve SSE `market_status` olayı `DOWN` durumuna geçmiştir. Ağ bağlantısı geri verildiğinde `BinanceProvider` yarı-açık soketi tespit edip otomatik yeniden bağlanmış ve **`15,48 sn`** içinde emirler yeniden `201 Created` ile açılmıştır.

**Canlı fiyat gecikmesi ve `perf_counter()` ölçümü (`15 Aralık 2026`, `scripts/measure_latency.py`, PR #132 & #142).** İlk olarak 10 dakikalık kesintisiz canlı koşuda (`2026-12-15T11:12:22Z → 11:22:23Z`, `600,92 sn`, 600 SSE `quote` olayı, 3.000 sembol fiyat örneği) tüm sembollerin fiyat yaşı ölçülmüştür (`docs/kabul/3.15-gecikme-ve-kesinti-olcumu.md`). Ardından Windows'ta `time.monotonic()` fonksiyonunun `15,6 ms` basamaklanmasını gidermek ve `/markets` yoklamasını SSE döngüsünden ayırmak amacıyla betik `time.perf_counter()` ve ayrı iş parçacığına geçirilmiş (`#139` / PR #142), 60 saniyelik yüksek çözünürlüklü yeniden ölçüm (`2026-12-15T12:21:10Z → 12:22:10Z`, `--duration 60 --markets-interval 1`, 60 SSE olayı, 60 `GET /markets` isteği; kırpılan negatif saat kayması `0`, SSE hatası `0`, `/markets` hatası `0`) alınmıştır. Ölçüm sonuçları Tablo 4.2'de özetlenmiştir.

Tablo 4.2. Kesinti ve canlı gecikme ölçümleri (`14–15 Aralık 2026`, `Intel Core i5-14500HX / 16 GB RAM / Windows 11 / Docker Compose`).

| Ölçüm / Metrik | Tarih (UTC) | Örnek | En İyi | Ortalama | p50 | p95 | En Kötü | >5 sn Aşım | Yöntem |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| Kesintide emirlerin kapanma süresi | 14 Ara 2026 | 1 | — | **5,38 sn** | — | — | 5,38 sn | — | `docker network disconnect`, `scripts/outage_test.py` |
| Bağlantı gelince emirlerin açılma süresi | 14 Ara 2026 | 1 | — | **15,48 sn** | — | — | 15,48 sn | — | `docker network connect`, aynı betik |
| Genel fiyat yaşı (10 dk, 5 sembol) | 15 Ara 2026 | 3.000 | 0,0 ms | **178,7 ms** | 71,9 ms | 708,6 ms | **2.808,1 ms** | **0** | `scripts/measure_latency.py` (600 SSE olayı) |
| `BTCUSDT` / `ETHUSDT` fiyat yaşı (10 dk) | 15 Ara 2026 | 600 / 600 | 0,0 / 0,7 ms | 44,2 / 69,5 ms | 23,5 / 38,2 ms | 150,2 / 235,3 ms | 729,2 / 652,6 ms | 0 / 0 | aynı 10 dk koşusu |
| `BNBUSDT` / `SOLUSDT` / `XRPUSDT` fiyat yaşı (10 dk) | 15 Ara 2026 | 600 × 3 | 0,4–0,7 ms | 211,2–297,1 ms | 135,6–159,4 ms | 700,8–1.060,3 ms | 1.116,4–2.808,1 ms | 0 | aynı 10 dk koşusu |
| Genel fiyat yaşı (`perf_counter`, 60 sn) | 15 Ara 2026 | 300 | 0,9 ms | **195,5 ms** | 56,9 ms | 759,7 ms | 2.313,6 ms | **0** | `measure_latency.py --duration 60 --markets-interval 1` (#139) |
| SSE `quote` teslim aralığı (`perf_counter`, 60 sn) | 15 Ara 2026 | 59 | 996,6 ms | **1.001,0 ms** | 1.001,1 ms | 1.003,5 ms | 1.005,3 ms | — | aynı `perf_counter` koşusu (#139) |
| `GET /markets` HTTP yanıtı (`perf_counter`, 60 sn) | 15 Ara 2026 | 60 | **2,7 ms** | **4,9 ms** | 4,5 ms | 6,8 ms | **13,2 ms** | — | ayrı yoklama iş parçacığı (#139) |

On dakikalık canlı ölçüm boyunca `market_status` kesintisiz `HEALTHY` kalmış ve 5 saniyelik bayatlık eşiği hiçbir sembolde aşılmamıştır (`0` aşım). `perf_counter()` yeniden ölçümünde SSE `quote` teslim aralığının ortalama `1.001,0 ms` (en fazla `1.005,3 ms`) ile 1 saniyelik hedefe tam uyduğu, `GET /markets` HTTP yanıt süresinin ise ortalama `4,9 ms` (p95 `6,8 ms`, en kötü `13,2 ms`) olduğu doğrulanmıştır.

---

## 4.5. Yedekleme ve Geri Yükleme

Veritabanı yedekleme ve geri yükleme süreci `ops/backup.sh` ve `ops/restore.sh` betikleriyle otomatikleştirilmiş ve `14 Aralık 2026` tarihinde gerçek Docker Compose ortamında uçtan uca denenmiştir (`docs/kabul/3.13-yedek-geri-yukleme.md`, PR #110). `ops/backup.sh` betiği `umask 077` izinleriyle sıkıştırılmış özel biçimde (`pg_dump -Fc`) yedek almakta, son 7 yedeği saklamakta ve `backups/` klasörünü `.gitignore` ile repo dışında tutmaktadır. `ops/restore.sh` betiği ise canlı veritabanına dokunmadan önce arşivi `pg_restore --list` ve geçici tam çözümleme (`pg_restore -f -`) ile doğrulamakta; doğrulama geçerse `backend` konteynerini durdurup tek atomik işlemde (`psql -v ON_ERROR_STOP=1 --single-transaction`) şemayı geri yüklemekte, trafiğe açmadan önce `python -m app.reconcile` mutabakatını çalıştırmakta ve son olarak `backend` servisini başlatıp `/ready` `HTTP 200` yanıtını doğrulamaktadır. Deneme adımları ve bozuk yedek koruma testleri Tablo 4.X'te özetlenmiştir.

Tablo 4.X. Yedekleme, geri yükleme ve bozuk arşiv koruma denemesi (`14 Aralık 2026`, PR #110).

| Adım / Senaryo | Komut / Girdi | Gözlenen Sonuç |
|---|---|---|
| 1. Yedek öncesi durum | `GET /ready` + `POST /auth/register` (`backup-pre`) | `/ready` HTTP 200 (`HEALTHY`, `symbols_open: 5`); `users` = **4** |
| 2. Yedek alma | `bash ops/backup.sh` | `backups/portfolio_20261214_021638.dump` (**22.385 bayt**, saklanan `1/7`) |
| 3. Yedek sonrası değişiklik | `POST /auth/register` (`backup-post`) | `users` = **5** |
| 4. Geri yükleme ve mutabakat | `bash ops/restore.sh backups/portfolio_20261214_021638.dump` | Tek işlemde geri yüklendi; trafik öncesi `reconcile`: **`4 hesap denetlendi · 0 tutarsızlık`**; `backend` açıldı ve `/ready` HTTP 200 |
| 5. Geri yükleme doğrulama | `SELECT count(*) FROM users` | `users` = **4** (`backup-pre` mevcut: `1`, `backup-post` silindi: `0`) |
| 6. Başlığı kesik yedek koruması | Geçerli yedeğin ilk 512 baytı | Çıkış kodu `1` (`pg_restore --list` reddetti); DB ve `backend` etkilenmedi (`users` = **4**) |
| 7. Veri bloğu kesik yedek koruması | Geçerli yedeğin ilk %85'i (TOC sağlam) | Çıkış kodu `1` (`pg_restore -f -` EOF yakaladı); DB ve `backend` etkilenmedi (`users` = **4**) |

Deneme sonucunda hem tam geri yükleme sonrası altı değişmezli mutabakatın `0 tutarsızlık` verdiği hem de bozuk veya yarım kalmış yedek dosyalarının mevcut veritabanını bozmadan erken aşamada reddedildiği kanıtlanmıştır.

---

## 5.2. Bilinen Sınırlamalar (K3 Sınırlamaları)

*(Final rapor taslağındaki 5.2 maddesinin sonundaki sarı `K3 sınırlamaları` yerine eklenecek, mevcut maddelerle çakışmayan K3 maddeleri):*

- **Mum geçmişinin bellek içi tutulması:** Bir dakikalık mumlar (`CandleStore`) veritabanına yazılmamakta, sembol başına bellekte en fazla 500 mum saklanmaktadır. Canlı kipte sunucu yeniden başladığında son 300 dakika Binance REST `klines` ile geri yüklenirken `replay` ve `random` kiplerinde mumlar uygulama açıldıktan sonra akan fiyatlardan birikmektedir.
- **`bookTicker` kaynaklı zaman damgası sınırı:** Binance `bookTicker` mesajı borsa üretim zamanı içermediğinden tazelik sunucunun alım anıyla (`received_at`) ölçülmektedir; ölçülen fiyat yaşı, ağ aktarımı sonrası sunucu içi işleme, SSE dağıtımı ve sakin sembollerdeki güncelleme aralığını kapsamaktadır.
- **Kesinti anlarında portföy geçmişi boşlukları ve bayat değerleme:** Fiyat bayatken anlık görüntü (`portfolio_snapshots`) yazılmadığı için kesinti aralıkları portföy grafiğinde boşluk olarak görünmekte, uydurma değer üretilmemektedir. Anlık `GET /portfolio` yanıtı ise açık pozisyonlardan en az biri bellekteki son bilinen bayat `bid` fiyatıyla değerlendiğinde bunu `stale: true` bayrağıyla kullanıcıya açıkça bildirmektedir (`#70`).

---

## Yazarlar Hakkında ve Yazar Katkıları (K3 Paragrafı)

**Mehmet Arda Kırat** (2023556054), Çukurova Üniversitesi Bilgisayar Mühendisliği Bölümü lisans öğrencisidir ve projede K3 (piyasa verisi ve değerleme) rolünü üstlenmiştir. Binance erişim denemesini (`docs/spike-binance.md`), `exchangeInfo` borsa kuralı senkronizasyonunu, birleşik `bookTicker` ve `kline_1m` WebSocket bağdaştırıcılarını, kopma sonrası mum boşluğu doldurma (`preserve_live`) mekanizmasını, `Clock`/`FakeClock` soyutlamasını, `GET /markets` (borsa kuralları ve `fee_rate` dâhil), `GET /markets/{symbol}/candles`, `GET /stream` SSE yayını, `QuoteGuard` tazelik bekçisi, `ReplayProvider` ve gerçek Docker ağ kesintisi testini, `GET /portfolio` tek sorgulu değerleme servisini (`net_deposits` ve `stale` bayrağı dâhil), `portfolio_snapshots` / `GET /portfolio/history` portföy geçmişini, fiyat alarmları ve saniyelik tetikleyici motorunu, 10 senaryolu para doğruluk testini, 10 dakikalık ve `perf_counter()` canlı gecikme ölçümlerini, `GET /ready` hazırlık denetimini ile `ops/backup.sh` ve `ops/restore.sh` yedekleme/geri yükleme betiklerini geliştirmiştir. Proje boyunca toplam 25 birleşmiş çekme isteği (PR) ve 18 sunucu test dosyası (125 test fonksiyonu) üretmiş; diğer ekip üyelerinin 33 birleşmiş PR'ını (K1'in 32 PR'ı, K2'nin `#144` PR'ı) incelemiş ve Kapı 0–3'te K2 maddelerinin çapraz onayını yürütmüştür. Raporun 2.7, 2.8, 3.8, 4.4 ve 4.5 bölümlerini, 5.2'deki K3 sınırlamalarını ile Ek A.2–A.3'ü yazmıştır.

---

## Ek Kaynaklar (APA 7 — Final Raporun `KAYNAKLAR` Listesine Eklenecekler)

*(Bölüm 2.7 ve 2.8'de atıf yapılan diğer tüm kaynaklar — `Binance (t.y.-a)`, `Brooker (2019)`, `Fette ve Melnikov (2011)`, `IFRS Foundation (2011)`, `Kleppmann ve Riccomini (2026)`, `Nielsen (2024)`, `Nygard (2018)`, `WHATWG (t.y.-a)`, `WHATWG (t.y.-b)` — final rapor taslağının `KAYNAKLAR` listesinde hâlihazırda mevcuttur. Yalnızca 2.7'ye yeni eklenen aşağıdaki iki doğrulanmış makale alfabetik sıraya eklenmelidir):*

Iovescu, D. ve Tudose, C. (2024). Real-time document collaboration—System architecture and design. *Applied Sciences*, 14(18), 8356. https://doi.org/10.3390/app14188356

Katagiri, R., Sone, T., Aihara, S. ve Kawamura, T. (2026). A resilient and extensible digital curling platform using Server-Sent Events and REST APIs. *Applied Sciences*, 16(14), 6886. https://doi.org/10.3390/app16146886

---

## Tablo 1.1, Tablo 4.6 ve Bölüm 5.1 İçin K3 Kurulum Süresi Kaydı (`TH4`)

- **K3 (Mehmet Arda Kırat):** `73 sn` (~1 dk 13 sn), `16 Aralık 2026` — yeni `git clone` + `.env.example` + boş volume + `docker compose up -d --build` (GitHub Codespaces, soğuk Docker imaj önbelleği); `db`/`backend` `healthy`, `GET /health` → `{"status":"ok"}`, `GET /ready` → `{"db":"ok","market":"HEALTHY","symbols_open":5}`, `localhost:5173` → `HTTP 200`, `python -m app.reconcile` → `0 hesap denetlendi · 0 tutarsızlık` (`docs/kabul/hafta-4.md`, PR #168).
