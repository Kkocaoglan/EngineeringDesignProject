# Ortak Bölüm Taslağı: Proje Özeti, Giriş ve Sonuçlar (K1)

Yazan: Kayahan Kocaoğlan (K1). Birleştirme ve son okuma: K2 (Hatice). Teslimden önce tüm `[[...]]` yer tutucuları gerçek çıktılarla değiştirilmelidir.

---

## PROJE ÖZETİ

Kâğıt üzerinde işlem (paper trading) simülatörleri gerçek para riske atmadan alım-satım pratiği sağlar; ancak böyle bir simülatörün güvenilir olması kendi başına bir mühendislik problemidir: sistem hata yüzünden sanal para yaratmamalı ya da kaybetmemeli ve bayat bir fiyattan işlem yapmamalıdır. Bu projede kullanıcılara 10.000 USDT sanal bakiye veren ve beş kripto parayı (BTC, ETH, BNB, XRP, SOL) Binance'in herkese açık piyasa verisinden gelen canlı fiyatlarla alıp satmalarını sağlayan **Sanal Portföy ve İşlem Simülatörü** geliştirilmiştir. Canlı veri yoksa sistem kayıtlı fiyatları yeniden oynatarak (`replay`) ya da rastgele yürüyüş algoritmasıyla fiyat üreterek (`random`) çalışabilir.

Sistem React/TypeScript, FastAPI, PostgreSQL ve Docker ile geliştirilmiştir. Para ve miktar değerleri veritabanında `NUMERIC(28,8)`, sunucuda `Decimal`, API'de string ve arayüzde `decimal.js` ile işlenir. Her emir ve bakiye hareketi hesap satırı kilitlenerek tek bir veritabanı işleminde yürütülür; tekrarlanan istekler `Idempotency-Key` ile etkisiz kılınır; `trades` ve `cash_entries` tabloları trigger ile yalnızca eklemeye açıktır ve bağımsız bir mutabakat komutu (`python -m app.reconcile`) defteri altı değişmez üzerinden denetler. Piyasa emrine ek olarak limit ve stop-zarar emirleri, fiyat alarmları ve sanal para yatırma/çekme sunulur. Kâr/zarar sunucuda hesaplanır ve tarayıcıya SSE üzerinden saniyede bir iletilir.

Doğrulama sonucunda sunucu tarafında `[[N: pytest -q son satiri]]` ve arayüz tarafında `[[DOGRULA: npx vitest run test sayısı]]` otomatik test her değişiklikte sürekli entegrasyonda çalışmaktadır. 50 eşzamanlı alım testi bakiyeyi eksiye düşürmeden tam üç işlem üretmiş (`test_concurrency.py::test_50_parallel_buys_exactly_3_succeed`), 10 senaryolu para testi son haneye kadar tutmuş (`test_money_scenarios.py`), yedek alma ve geri yükleme denemesinde (22.385 bayt arşiv, `docs/kabul/3.13-yedek-geri-yukleme.md`) geri yükleme sonrası mutabakat 4 hesapta 0 tutarsızlık vermiştir. Gerçek ağ kesintisi testinde emirler 5,38 sn içinde kapanmış, bağlantı gelince 15,48 sn içinde yeniden açılmış (`docs/kabul/3.12-replay-ve-kesinti-testi.md`); 10 dakikalık canlı ölçümde ortalama fiyat yaşı 178,7 ms, en kötüsü 2.808,1 ms olmuş ve 5 sn bayatlık eşiği hiç aşılmamıştır (`docs/kabul/3.15-gecikme-ve-kesinti-olcumu.md`). Kullanılabilirlik testi (`[[DOGRULA: katılımcı sayısı ve SUS ortalaması]]`) sonuçları ilgili bölümlerde sunulmuştur. Sistem Caddy ters vekili ve otomatik HTTPS ile `[[adres]]` adresinde yayınlanmak üzere yapılandırılmıştır. Gerçek parayla işlem, kaldıraç ve emir defteri derinliği kapsam dışıdır.

**Anahtar Kelimeler:** işlem simülatörü, gerçek zamanlı piyasa verisi, işlem bütünlüğü, idempotency, limit emir

---

## 1. PROJEYE GİRİŞ

Kripto para piyasaları haftanın her günü ve günün her saati açıktır; internete bağlı herkes bir mobil uygulamayla işlem yapabilir. Bu kolay erişim deneyimsiz birçok bireysel yatırımcıyı piyasaya çekmektedir ve gerçek parayla öğrenmek pahalıdır. Uluslararası Ödemeler Bankası'nın büyük kripto platformlarının Ağustos 2015 – Aralık 2022 verilerine dayanan çalışması, neredeyse bütün ülkelerde kripto uygulaması kullanıcılarının çoğunluğunun bitcoin varlıklarında zarar ettiğini göstermiştir (Cornelli vd., 2023). Hisse senedi tarafında da benzer bir tablo vardır: Barber vd. (2022), dikkat çeken varlıklara yönelen bireysel alımların ardından getirilerin zayıf kaldığını, en çok alınan hisselerin sonraki 20 günde ortalama yaklaşık %4,7 negatif anormal getiri verdiğini bulmuştur. Bu bulgular, gerçek para riske atılmadan ve gerçekçi maliyetlerle pratik yapılabilecek bir ortama duyulan ihtiyacı göstermektedir.

Böyle bir simülatörün yalnızca fiyatları ekranda göstermesi yeterli değildir; temel mühendislik sorunu, eşzamanlı istekler, ağ tekrarları ve veri kesintileri altında hesap defterinin tutarlılığını korumaktır. Kayan noktalı sayılarla yapılan para hesapları yuvarlama hatalarına, kilitlenmemiş bakiye güncellemeleri çift harcamaya, bayat fiyatlarla yapılan işlemler ise gerçek dışı gerçekleşmelere yol açar.

CEN317 proje tanımı (Proje 42: Crypto/Stock Portfolio Simulator) kullanıcıların sanal bakiyeyle kripto para ya da hisse alıp satabildiği, fiyat dalgalanmalarını harici bir finans API'sinden anlık veriyle ya da periyodik rastgele değişim algoritmasıyla simüle eden ve portföy kâr/zararını anlık hesaplayan bir sistem istemektedir. **Sanal Portföy ve İşlem Simülatörü** her iki zorunlu maddeyi de karşılar: canlı fiyatlar Binance'in herkese açık piyasa verisinden gelir; internet yoksa kayıtlı fiyatlar yeniden oynatılır (`replay`) ya da rastgele yürüyüş algoritmasıyla fiyat üretilir (`random`). Kâr/zarar sunucuda hesaplanır ve tarayıcıya saniyede bir iletilir. Projenin doğrulanabilir tasarım hedefleri Tablo 1.1'de özetlenmiştir.

Tablo 1.1. Tasarım hedefleri, kabul ölçütleri ve final kanıtları.

| Hedef | Kabul ölçütü | Kanıt | Durum |
|---|---|---|---|
| TH1 Paranın doğruluğu | 50 eşzamanlı alımda bakiye ≥ 0 ve defter = bakiye; tekrar eden istek tek işlem; 10 senaryolu para testi son haneye kadar tutar; açık emir iptal/gerçekleşme yarışı ve paralel çekme tutarlı | `test_concurrency.py::test_50_parallel_buys_exactly_3_succeed` (`[[DOGRULA: 10 tekrar çıktısı]]`), `test_money_scenarios.py` (10 senaryo, `scenarios.csv`), `test_order_service.py`, `test_account_transfers.py::test_10_parallel_withdrawals_never_overdraw`, `test_limit_stop_orders.py::test_cancel_and_fill_race_is_mutually_exclusive`, `test_reconcile.py`, `test_reconcile_costs.py`, `docs/kabul/3.13-yedek-geri-yukleme.md` (0 tutarsızlık) | Karşılandı |
| TH2 Uydurma fiyat yok | 5 sn'den eski fiyatla ya da kopuk bağlantıda emir 409 `QUOTE_STALE`; alarm ve limit/stop emir bayat fiyatla tetiklenmez; canlı kesinti ve gecikme ölçülür | `test_quote_guard.py::test_orders_close_on_stale_quote_and_reopen_when_fresh`, `test_outage_recovery.py::test_outage_closes_orders_and_reconnect_reopens_them`, `test_limit_stop_orders.py::test_fill_open_order_limit_buy_matches_guide_formula`, `test_triggers_and_alerts.py`, `scripts/outage_test.py`; kesinti 5,38 sn'de kapanma / 15,48 sn'de açılma (`docs/kabul/3.12`), 10 dk ölçümde 0 bayatlık aşımı (`docs/kabul/3.15`) | Karşılandı |
| TH3 Güvenlik | Argon2id (ayrı iş parçacığı havuzu); başkasının kaydı 404; yabancı `Origin` 403; hız sınırında 429; canlıda HTTPS, `Secure` çerez ve kapalı iç portlar | `test_auth.py`, `test_auth_threads.py`, `test_security.py`, `test_rate_limit.py`, `test_register_limit.py`, `test_order_input_limits.py`, `test_request_limits.py`, `test_config_validation.py`, `test_account_transfers.py::test_foreign_origin_is_rejected_with_403`, `test_limit_stop_orders.py::test_list_orders_and_cancel_own_vs_other_user`, `docker-compose.prod.yml`, `deploy/Caddyfile` | Karşılandı |
| TH4 Kurulum | Ekibin üç üyesi de temiz klonda yalnızca `README.md` ile 15 dakikada kurar (rehberdeki "ekip dışı" şartı yerine ekip kararı); sistem bulutta yayında | `README.md`, `docker-compose.yml`, `docker-compose.prod.yml`, `deploy/setup.sh`, `deploy/README.md`, yayın adresi `[[adres]]`, `[[DOGRULA: üç üyenin kurulum süreleri (docs/kabul/hafta-4.md)]]` | `[[DOGRULA: canlı yayın ve 15 dk temiz kurulum kaydı]]` |
| TH5 Otomatik doğrulama | Her PR'da sunucu ve arayüz kontrolleri CI'da çalışır | `.github/workflows/ci.yml` (`ruff`, Alembic tek head + ileri-geri-ileri, `pytest -q`, OpenAPI fark kontrolü; `npm run lint`, `tsc`, `vitest`, `build`), sunucu `[[N: pytest -q son satiri]]`, Vitest `[[DOGRULA: npx vitest run sayısı]]`, Playwright (`[[DOGRULA: akış sayısı; #137 birleşince CI'da]]`) | Karşılandı (birim/entegrasyon CI'da; E2E yerelde) |
| TH6 Kullanılabilirlik | Ekip dışı katılımcılarla görev testi ve SUS değerlendirmesi | `[[DOGRULA: kullanılabilirlik testi belgesi, katılımcı sayısı ve SUS ortalaması]]` | `[[DOGRULA: tamamlanma durumu]]` |

Proje üç öğrenci tarafından yürütülmüştür; dört haftalık geliştirme takvimi (5 Ekim – 1 Kasım 2026) ara rapordan sonra kalan işler ve geri bildirimlerle Aralık 2026'ya kadar uzatılmıştır. Final sürümde piyasa emrine ek olarak limit ve stop-zarar emirleri, fiyat alarmları ve sanal para yatırma/çekme eklenmiş; tek sunuculu Caddy + HTTPS üretim kurulumu (`docker-compose.prod.yml`, `deploy/`) hazırlanmış ve uygulama `[[adres]]` adresinde yayına alınmıştır. Gerçek parayla işlem, kaldıraç, emir defteri derinliği, birden fazla borsa ve iki aşamalı kimlik doğrulama kapsam dışıdır.

Bölüm 2'de benzer uygulamalar ve kararların dayandığı literatür, Bölüm 3'te yöntem ve tasarım, Bölüm 4'te sistemin çalışması ve ölçülen sonuçlar, Bölüm 5'te sonuçlar, bilinen sınırlamalar ve gelecek çalışmalar verilmektedir. Her üyenin katkısı Yazarlar bölümünde yer alır.

---

## 5. SONUÇLAR

### 5.1. Hedeflere Göre Değerlendirme

- **TH1 (Paranın doğruluğu):** Karşılanmıştır; 50 eşzamanlı alım testi (`test_concurrency.py::test_50_parallel_buys_exactly_3_succeed`), paralel 10 çekme testi (`test_account_transfers.py::test_10_parallel_withdrawals_never_overdraw`), 10 tekrarlı iptal–gerçekleşme yarışı testi (`test_limit_stop_orders.py::test_cancel_and_fill_race_is_mutually_exclusive`) ve 10 senaryolu para testi (`test_money_scenarios.py`) geçmiş, yedek geri yükleme denemesinde (`docs/kabul/3.13-yedek-geri-yukleme.md`) mutabakat 4 hesapta 0 tutarsızlık vermiştir.
- **TH2 (Uydurma fiyat yok):** Bayat fiyatta emir reddi (`409 QUOTE_STALE`) ile açık emir ve alarmların bayat fiyatla tetiklenmemesi otomatik testlerle doğrulanmıştır (`test_quote_guard.py`, `test_outage_recovery.py`, `test_limit_stop_orders.py`, `test_triggers_and_alerts.py`); gerçek ağ kesintisinde emirler 5,38 sn'de kapanmış ve 15,48 sn'de yeniden açılmış, 10 dakikalık canlı ölçümde ortalama fiyat yaşı 178,7 ms olmuş ve 5 sn eşiği hiç aşılmamıştır. Karşılanmıştır.
- **TH3 (Güvenlik):** Karşılanmıştır; Argon2id ayrı iş parçacığı havuzu, imzalı `httpOnly` (`Secure` canlıda) oturum çerezi, `Origin` kontrolü (403 `BAD_ORIGIN`), hız sınırları (429), 64 KiB gövde sınırı (413), başkasının kaydında 404 yalıtımı ve kapalı iç portlar otomatik testler ile `docker-compose.prod.yml` / `deploy/Caddyfile` yapılandırmasıyla doğrulanmıştır.
- **TH4 (Kurulum):** Yerel kurulum (`README.md`, `docker-compose.yml`) ve tek komutlu canlı kurulum betiği (`deploy/setup.sh`, `deploy/README.md`) hazırdır; üç üyenin temiz klonda 15 dakikalık kurulum denemesi ve `[[adres]]` canlı doğrulama sonucu `[[DOGRULA: docs/kabul/hafta-4.md kaydı]]` üzerinden teyit edilecektir.
- **TH5 (Otomatik doğrulama):** Birim ve entegrasyon düzeyinde karşılanmıştır; `.github/workflows/ci.yml` her PR ve `main` itmesinde sunucu (`[[N: pytest -q son satiri]]`, Alembic tek head ve ileri-geri-ileri, OpenAPI farkı) ve arayüz (`lint`, `tsc`, `[[DOGRULA: Vitest sayısı]]`, `build`) kontrollerini çalıştırmaktadır; Playwright uçtan uca akışları ise yerelde koşmaktadır.
- **TH6 (Kullanılabilirlik):** `[[DOGRULA: kullanılabilirlik testi katılımcı sayısı, görev başarı oranı ve SUS ortalaması]]`.

### 5.2. Bilinen Sınırlamalar

- Sunucu tek süreçle (`--workers 1`) çalışır; son fiyatlar ve hız sınırı sayaçları bellektedir. Birden fazla işçiyle çalışmak için ortak bir bellek deposu (ör. Redis) gerekir.
- Otomatik yedek veri kaynağına geçiş (failover) yoktur; Binance kesilince emirler kapanır, `MARKET_SOURCE=replay` elle seçilen bir B planıdır (`deploy/README.md`, `README.md`).
- Emirler en iyi alış-satış (bid/ask) fiyatından ve tek seferde gerçekleşir; emir defteri derinliği ve parçalı gerçekleşme modellenmez. Stop emri yalnızca satış (`SELL`) yönündedir.
- Para yatırma ve çekme işlemleri simülasyondur; gerçek ödeme altyapısı yoktur.
- Oturum çerezi durumsuzdur; çıkış çerezi siler ancak süresi dolmamış bir kopya 7 gün geçerli kalır. İki aşamalı kimlik doğrulama yoktur.
- Giriş hız sınırı e-posta başınadır; çok sayıda farklı e-postayla yapılan denemeler 2 iş parçacıklı Argon2 havuzunu meşgul edebilir. Bilinmeyen adres (404) ve yanlış yöntem (405) cevapları projenin hata biçimi yerine FastAPI varsayılan biçiminde döner.
- Playwright uçtan uca testleri `.github/workflows/ci.yml` içinde çalışmaz, yalnızca yerel ortamda yürütülür.
- `[[DOGRULA: K2 arayüz sınırlamaları — ör. erişilebilirlik ve tarayıcı bildirim desteği]]`
- `[[DOGRULA: K3 piyasa sınırlamaları — ör. bulut bölgesinde Binance erişimi ve uzun kesinti davranışı]]`

### 5.3. Gelecek Çalışmalar

- Çok süreçli (multi-worker) ölçekleme için Redis tabanlı ortak fiyat ve hız sınırı deposu eklenmesi.
- Emir defteri derinliği ve parçalı gerçekleşmeyi (partial fill) destekleyen daha gerçekçi bir gerçekleşme modeli geliştirilmesi.
- Daha geniş bir örneklemle tekrarlanan kullanılabilirlik çalışması yapılması ve simülatörün öğrenme etkisinin ölçülmesi.
- Desteklenen sembollerin ve borsa kurallarının tamamen sunucudan beslenmesiyle yalnızca ayar değiştirerek yeni varlık eklenebilmesi.
- Playwright uçtan uca testlerinin sürekli entegrasyon (CI) hattına dahil edilmesi.
- Oturum iptal listesi (sunucu taraflı geçersiz kılma) ve iki aşamalı kimlik doğrulama (2FA) eklenmesi.
