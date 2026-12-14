# ADR 0004 — Canlı piyasa kesintisinde otomatik failover yapılmaması

**Durum:** Kabul edildi (Ek Rehber v1.1 §3.1)

**Karar:** Canlı Binance piyasa verisi (`MARKET_SOURCE=live`) koptuğunda veya bir sembole `QUOTE_STALE_SECONDS` (varsayılan 5 sn) boyunca taze fiyat gelmediğinde sistem otomatik olarak başka bir veri sağlayıcısına (`ReplayProvider`, `RandomWalkProvider` ya da ikincil bir borsaya) **geçmez**. `QuoteGuard` ilgili sembolü (veya tüm piyasayı `DOWN` durumuna alarak tüm sembolleri) işleme kapatır; emir motoru `409 QUOTE_STALE` döner ve arayüzde kesinti uyarısı gösterilir. İnternetsiz ortam veya kontrollü demo için kaynak değişikliği yalnızca `.env` üzerinden elle `MARKET_SOURCE=replay` (veya `random`) seçilerek yapılır; ayar başlangıçta okunduğu için değişiklik sonrasında backend yeniden başlatılır.

**Neden:**
- **Uydurma fiyat yasağı:** Proje kuralına (`CLAUDE.md`) göre fiyat yoksa ya da eskiyse emir reddedilir, asla fiyat uydurulmaz. Canlı modda sessizce kayıtlı veya rastgele fiyatlara düşmek kullanıcıyı gerçek olmayan bir piyasa fiyatından işlem yapmaya zorlar.
- **Şeffaf mod ayrımı:** Elle `MARKET_SOURCE=replay` veya `random` seçildiğinde SSE `market_status` olayı `source` alanını açıkça `"replay"` / `"random"` olarak yayınlar ve arayüzde sabit turuncu uyarı bandı (`REPLAY — kayıtlı veri, canlı değil`) görünür; kullanıcı hangi modda olduğunu her an bilir.
- **Basit ve güvenilir toparlanma:** Kesintide veritabanına hatalı işlem yazılmaz; bağlantı geri geldiğinde `BinanceProvider` üstel bekleme (`1, 2, 4... maks 30 sn`) ile kendiliğinden yeniden bağlanır ve taze fiyat akışı başlayınca emirler otomatik olarak açılır.

**Alternatifler:**
- *Otomatik `ReplayProvider` / `RandomWalkProvider` failover'ı:* Kullanıcı fark etmeden sahte veya geçmiş fiyatla emir verebileceği için reddedildi.
- *İkincil canlı borsa adaptörü (ör. Kraken/Coinbase):* Farklı sembol/filtre kuralları, likidite farkı ve 4 haftalık ders kapsamını aşan bakım maliyeti nedeniyle reddedildi.
- *Son bilinen fiyatla işleme devam etmek:* Bayat fiyattan arbitraj/yanlış değerleme üreteceği için reddedildi.

**Sonuçlar:**
- Kesinti anında emirler ~5 sn içinde `409 QUOTE_STALE` ile kapanır ve bağlantı geri gelince müdahalesiz yeniden açılır (doğrulama: `docs/kabul/3.12-replay-ve-kesinti-testi.md`).
- Portföy anlık görüntü kaydedicisi (`portfolio_snapshots`) bayat fiyatlı dakikalarda değer uydurmaz, o dakikanın kaydını atlar.
