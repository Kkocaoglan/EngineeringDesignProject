# K1 · Veri modeli, tutarlılık, güvenlik ve para güvenliği

Yazan: Kayahan Kocaoğlan (K1). Rehber 1.15. Bu bölümdeki her iddianın kanıtı ilgili test ya da dosyadır.

## 1. Veri modeli

Tüm para ve miktar sütunları `NUMERIC(28,8)`. Python tarafında `Decimal`, API'de 8 ondalıklı string.
Şema yalnızca Alembic migration'larıyla değişir (`0001`–`0003`), CI tek head ve ileri-geri-ileri kontrolü yapar.

| Tablo | Amaç | Önemli kısıtlar |
|---|---|---|
| `users` | Giriş bilgisi | `email` UNIQUE, şifre Argon2id hash |
| `accounts` | Kullanıcı başına bir hesap, nakit bakiyesi | `user_id` UNIQUE, `CHECK cash >= 0` |
| `cash_entries` | Nakit hareket defteri (INITIAL, BUY, SELL) | `kind` CHECK, `trade_id` → `trades`, **yalnızca ekleme** (trigger) |
| `assets` | Binance borsa kuralları (tick, step, min_qty, min_notional) | adımlar > 0, alt sınırlar ≥ 0 |
| `orders` | Emir ve idempotency kaydı, ilk cevabın kopyası (`response` JSONB) | `UNIQUE(account_id, idempotency_key)`, `side` ve `status` CHECK |
| `trades` | Gerçekleşen işlem: fiyat, komisyon, işlem anındaki bid/ask, kaynak | `order_id` UNIQUE, miktar ve fiyat > 0, `source IN (live, replay, random)`, **yalnızca ekleme** |
| `positions` | Hesap başına sembol miktarı ve toplam maliyet | `UNIQUE(account_id, symbol)`, miktar ≥ 0, maliyet ≥ 0 |
| `portfolio_snapshots` | Dakikalık portföy değeri (grafik için) | `equity >= 0`, `(account_id, taken_at)` indeksi |

`trades` ve `cash_entries` üzerinde `BEFORE UPDATE OR DELETE` trigger'ı her değişikliği reddeder. Düzeltme gerekirse yeni kayıt yazılır.
Kanıt: `test_db_trading_tables.py::test_trades_cannot_be_updated`, `test_trades_cannot_be_deleted`, `test_cash_entries_cannot_be_updated_or_deleted`.

## 2. Tutarlılık: bir emir nasıl işlenir

`backend/app/orders/service.py` içindeki `execute_order` tek bir veritabanı transaction'ında şu sırayı izler:

1. **Kilit:** `SELECT … FROM accounts … FOR UPDATE`. Aynı hesabın emirleri sıraya girer.
2. **Idempotency:** Aynı `Idempotency-Key` daha önce kullanıldıysa yeni işlem yapılmaz, ilk cevap aynen döner. İçerik farklıysa (`request_hash` uyuşmazsa) 422 `IDEMPOTENCY_KEY_REUSED`. Kilitten kaçan nadir yarışta `UNIQUE` hatası yakalanır ve yine ilk cevap döner.
3. **Fiyat:** Taze fiyat yoksa 409 `QUOTE_STALE`. Fiyat uydurulmaz. Beklenen fiyattan `PRICE_TOLERANCE`'tan fazla sapma varsa 409 `PRICE_MOVED`.
4. **Kontroller:** stepSize'a aşağı yuvarlama, en az miktar ve tutar, derinlik, yeterli bakiye ve pozisyon.
5. **Yazma:** `orders`, `trades`, `cash_entries`, `positions` ve `accounts.cash` aynı transaction'da yazılır, sonra commit edilir.

Bir adım hata verirse hiçbir tabloya satır yazılmaz.
Kanıt: `test_order_service.py::test_crash_before_commit_writes_nothing`, `test_insufficient_funds`, `test_stale_quote`, `test_price_moved_more_than_tolerance`, `test_same_key_in_parallel_gives_one_trade`.

**Eşzamanlılık:** Bakiyesi yalnızca 3 alıma yeten bir hesaba aynı anda 50 alım isteği gönderilir. Tam 3'ü başarılı olur ve bakiye eksiye düşmez. Test gerçek veritabanı bağlantılarıyla çalışır.
Kanıt: `test_concurrency.py::test_50_parallel_buys_exactly_3_succeed`.

**Mutabakat:** `python -m app.reconcile` şunları denetler: nakit = defter toplamı, pozisyon = işlemlerin toplamı, eksik pozisyon satırı, maliyet tutarlılığı, sıfır miktarda sıfırdan farklı maliyet, işlem başına tek nakit kaydı, işlemsiz nakit kaydı. Her PR'da testle çalışır.
Kanıt: `test_reconcile.py`, `test_reconcile_costs.py`.

## 3. Güvenlik

| Konu | Uygulama | Kanıt |
|---|---|---|
| Şifre | Argon2id, ayrı 2 iş parçacıklı havuzda (event loop'u kilitlemez) | `test_auth_threads.py` |
| Oturum | İmzalı, süreli `httpOnly` çerez (`itsdangerous`, 7 gün) | `test_login_sets_httponly_cookie_and_me_works`, `test_me_with_tampered_cookie_returns_401` |
| CSRF | Durum değiştiren isteklerde `Origin` kontrolü, yabancı köken 403 `BAD_ORIGIN` | `test_security.py::test_state_changing_requests_from_foreign_origin_are_rejected` |
| Hız sınırı | Giriş: e-posta başına dakikada 5. Emir: hesap başına saniyede 5. Kayıt: genel dakikada 20. Hepsi 429 ve `Retry-After` | `test_rate_limit.py`, `test_register_limit.py` |
| Yetki | Hesap istek gövdesinden seçilemez. Başkasının işlemi 404 döner, var olup olmadığı sızmaz | `test_user_cannot_read_other_users_trade_by_id`, `test_account_cannot_be_chosen_by_request_body` |
| Girdi | Sayılar string, en fazla 12 tam + 8 ondalık. 422 cevabı girdiyi geri göndermez. Gövde en fazla 64 KiB | `test_order_input_limits.py`, `test_request_limits.py` |
| Ayarlar | `SECRET_KEY`, `FEE_RATE`, `PRICE_TOLERANCE`, `MARKET_SOURCE` açılışta doğrulanır | `test_config_validation.py` |
| Ağ | docker-compose portları yalnızca `127.0.0.1`'e açık | `docker-compose.yml` |

## 4. Para güvenliği listesi

- [x] Para ve miktar hiçbir yerde float değil: DB `NUMERIC(28,8)`, backend `Decimal(str)`, API string, frontend `decimal.js`.
- [x] Yuvarlama yalnızca `app/money.py`'de: 8 ondalık, `ROUND_HALF_EVEN`; miktar stepSize'a aşağı yuvarlanır.
- [x] Kayıtta bakiye tam `10000.00000000` ve tek `INITIAL` kaydı var (`test_register_creates_user_with_starting_cash`).
- [x] Bakiye ve pozisyon eksiye düşemez (DB `CHECK`).
- [x] İşlem ve nakit kayıtları silinemez, değiştirilemez (trigger).
- [x] Aynı emir iki kez işlenmez (idempotency + UNIQUE).
- [x] Fiyat yoksa ya da eskiyse emir reddedilir.
- [x] Rehberdeki 4 adımlı örnek birebir tutar (`test_worked_example_cash_and_realized_pnl`).
- [x] 10 senaryolu para testi CI'da (`test_money_scenarios.py`, `tests/fixtures/scenarios.csv`).
- [x] Mutabakat 0 tutarsızlık veriyor.

## 5. Bilinen sınırlamalar (K1 alanı)

- Hız sınırı sayaçları bellekte tutulur. Uygulama tek worker çalıştığı için doğrudur, birden fazla worker'da paylaşılmaz.
- Oturum çerezi durumsuzdur. Çıkış çerezi siler ama süresi dolmamış bir kopya 7 gün geçerli kalır.
- Giriş sınırı e-posta başınadır. Çok sayıda farklı e-postayla yapılan denemeler Argon2 havuzunu meşgul edebilir (havuz 2 iş parçacığıyla sınırlı).
- Bilinmeyen adres (404) ve yanlış yöntem (405) cevapları projenin hata biçiminde değil, framework'ün varsayılan biçiminde döner.
