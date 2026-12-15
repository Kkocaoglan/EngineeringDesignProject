# K1 · Veri modeli, tutarlılık, güvenlik ve para güvenliği

Yazan: Kayahan Kocaoğlan (K1). Rehber 1.15. Bu bölümdeki her iddianın kanıtı ilgili test ya da dosyadır.

## 1. Veri modeli

Tüm para ve miktar sütunları `NUMERIC(28,8)`. Python tarafında `Decimal`, API'de 8 ondalıklı string.
Şema yalnızca Alembic migration'larıyla değişir (`0001`–`0005`; `0004_trades_source.py`, `0005_alerts_limit_orders_transfers.py`); CI (`.github/workflows/ci.yml`) tek head ve `upgrade head` → `downgrade base` → `upgrade head` kontrolü yapar. Tablo tanımları ve kısıtları `backend/app/models.py` içindedir.

| Tablo | Amaç | Önemli kısıtlar |
|---|---|---|
| `users` | Giriş bilgisi | `email` UNIQUE, şifre Argon2id hash |
| `accounts` | Kullanıcı başına bir hesap, nakit bakiyesi | `user_id` UNIQUE, `CHECK cash >= 0` |
| `cash_entries` | Nakit hareket defteri (`INITIAL`, `BUY`, `SELL`, `DEPOSIT`, `WITHDRAW`) | `kind` CHECK, `trade_id` → `trades`, `UNIQUE(account_id, idempotency_key)`, `DEPOSIT`/`WITHDRAW` için `idempotency_key IS NOT NULL`, `trade_id IS NULL` ve işaret kontrolü (`ck_cash_entries_transfer`), **yalnızca ekleme** (trigger) |
| `assets` | Binance borsa kuralları (tick, step, min_qty, min_notional) | adımlar > 0, alt sınırlar ≥ 0 |
| `orders` | Emir (`MARKET`, `LIMIT`, `STOP`) ve idempotency kaydı, ilk cevabın kopyası (`response` JSONB) | `UNIQUE(account_id, idempotency_key)`, `side` ve `status` (`OPEN`, `FILLED`, `CANCELLED`, `REJECTED`) CHECK, `order_type` CHECK, `limit_price` / `stop_price` türle birebir ve > 0, `STOP` yalnızca `SELL`, `reject_reason`, kısmi indeks `ix_orders_open_symbol` (`status = 'OPEN'`) |
| `trades` | Gerçekleşen işlem: fiyat, komisyon, işlem anındaki bid/ask, kaynak | `order_id` UNIQUE, miktar ve fiyat > 0, `source IN (live, replay, random)`, **yalnızca ekleme** |
| `positions` | Hesap başına sembol miktarı ve toplam maliyet | `UNIQUE(account_id, symbol)`, miktar ≥ 0, maliyet ≥ 0 |
| `portfolio_snapshots` | Dakikalık portföy değeri (grafik için) | `equity >= 0`, `(account_id, taken_at)` indeksi |
| `price_alerts` | Fiyat alarmları (`ABOVE`/`BELOW`) ve tetiklenme kaydı (`triggered_at`, `triggered_price`) | `direction IN ('ABOVE', 'BELOW')`, `price > 0`, `status IN ('ACTIVE', 'TRIGGERED', 'CANCELLED')`, kısmi indeks `ix_price_alerts_active_symbol` (`status = 'ACTIVE'`) |

Final dönemde eklenen migration `0005` ile `price_alerts` tablosu oluşturulmuş; `orders` tablosuna `order_type`, `limit_price`, `stop_price`, `reject_reason` sütunları ile `OPEN`/`CANCELLED`/`REJECTED` durumları ve kısmi indeks eklenmiş; `cash_entries` tablosu `DEPOSIT`/`WITHDRAW` türleri, `idempotency_key`, `request_hash` ve `UNIQUE(account_id, idempotency_key)` kısıtıyla genişletilmiştir (`backend/app/models.py`).

`trades` ve `cash_entries` üzerinde `BEFORE UPDATE OR DELETE` trigger'ı her değişikliği reddeder. Düzeltme gerekirse yeni kayıt yazılır.
Kanıt: `test_db_trading_tables.py::test_trades_cannot_be_updated`, `test_trades_cannot_be_deleted`, `test_cash_entries_cannot_be_updated_or_deleted`.

## 2. Tutarlılık: bir emir nasıl işlenir

`backend/app/orders/service.py` içindeki `execute_order` tek bir veritabanı transaction'ında şu sırayı izler:

1. **Kilit:** `SELECT … FROM accounts … FOR UPDATE`. Aynı hesabın emirleri sıraya girer.
2. **Idempotency:** Aynı `Idempotency-Key` daha önce kullanıldıysa yeni işlem yapılmaz, ilk cevap aynen döner. İçerik farklıysa (`request_hash` uyuşmazsa) 422 `IDEMPOTENCY_KEY_REUSED`. Kilitten kaçan nadir yarışta `UNIQUE` hatası yakalanır ve yine ilk cevap döner.
3. **Fiyat (`MARKET`):** Taze fiyat yoksa 409 `QUOTE_STALE`. Fiyat uydurulmaz. Beklenen fiyattan `PRICE_TOLERANCE`'tan fazla sapma varsa 409 `PRICE_MOVED`.
4. **Kontroller:** stepSize'a aşağı yuvarlama, en az miktar ve tutar, derinlik, yeterli kullanılabilir bakiye (`available_cash`) ve pozisyon.
5. **Yazma:** `orders`, `trades`, `cash_entries`, `positions` ve `accounts.cash` aynı transaction'da yazılır, sonra commit edilir.

Bir adım hata verirse hiçbir tabloya satır yazılmaz.
Kanıt: `test_order_service.py::test_crash_before_commit_writes_nothing`, `test_insufficient_funds`, `test_stale_quote`, `test_price_moved_more_than_tolerance`, `test_same_key_in_parallel_gives_one_trade`, `test_limit_stop_orders.py::test_market_buy_cannot_spend_cash_reserved_by_open_limit_buy`.

### Sanal para yatırma/çekme ve kullanılabilir bakiye (`available_cash`)

`backend/app/account/service.py`, `router.py` ve `schemas.py` üzerinden `POST /account/deposit`, `POST /account/withdraw` ve `GET /account/transfers` (son 50 kayıt) sunulur. Bu işlemler simülasyondur, gerçek ödeme altyapısına bağlanmaz. Tutar string olarak alınır (`0 < amount <= 1000000`, en fazla 12 tam + 8 ondalık hane). Her transfer hesap satırını `FOR UPDATE` ile kilitler, `Idempotency-Key` zorunlu tutar; aynı anahtar ve aynı içerikle tekrar geldiğinde ikinci kayıt yazmadan ilk cevabı (`cash_after` defterden hesaplanarak) döner, farklı tutar ya da türde 422 `IDEMPOTENCY_KEY_REUSED` verir.

`reserved_cash`, açık `LIMIT BUY` emirlerinin `quantity × limit_price × (1 + fee_rate)` toplamıdır; `available_cash = accounts.cash − reserved_cash` olarak hesaplanır ve `GET /me` (`backend/app/auth/router.py`), para çekme (`withdraw`) ve yeni alım emirleri bu sınırı uygular.
Kanıt: `test_account_transfers.py::test_deposit_increases_balance_and_reconciles`, `test_withdraw_decreases_balance_and_reconciles`, `test_withdraw_more_than_cash_returns_422_and_writes_nothing`, `test_idempotency_same_key_same_amount_returns_first_response`, `test_idempotency_same_key_different_amount_or_kind_returns_422`, `test_available_cash_respects_open_limit_buy_orders`, `test_10_parallel_withdrawals_never_overdraw`.

### Limit ve stop-zarar emirleri, `fill_open_order` ve iptal yarışı

`POST /orders` (`backend/app/orders/router.py`, `service.py`) `type` alanıyla `MARKET`, `LIMIT` (`BUY`/`SELL`) ve `STOP` (yalnızca `SELL`) destekler. `LIMIT`/`STOP` emri verilirken canlı fiyat okunmaz; filtreler tetik fiyatıyla kontrol edilir, hesap başına en fazla 20 açık emir (`TOO_MANY_OPEN_ORDERS`), alışta `available_cash`, satışta `eldeki miktar − açık satış emirleri` denetlenir ve `orders` tablosuna `OPEN` satırı yazılır (`trades`/`cash_entries` yazılmaz). Kullanıcı `GET /orders?status=…` ile emirlerini listeler ve `DELETE /orders/{order_id}` ile açık emrini iptal eder (başkasının emri de 404 `ORDER_NOT_FOUND`, açık değilse 409 `ORDER_NOT_OPEN`).

Saniyede bir çalışan tetikleyici (`backend/app/triggers/engine.py`), koşulu sağlanan (`LIMIT BUY: ask <= limit_price`, `LIMIT SELL: bid >= limit_price`, `STOP SELL: bid <= stop_price`) açık emirler için `fill_open_order` fonksiyonunu çağırır. `fill_open_order` ve `cancel_order` aynı kilit sırasını izler (önce `Account FOR UPDATE`, sonra `Order FOR UPDATE`); böylece kilitlenme (deadlock) oluşmaz ve iptal ile gerçekleşme aynı anda gelse bile emir ya `CANCELLED` (0 işlem) ya `FILLED` (1 işlem, iptal 409 `ORDER_NOT_OPEN`) olur. Fiyat bayatsa (`QuoteStale`) gerçekleşme yapılmaz. Koşul sağlandığında `fill_open_order`, piyasa emriyle ortak `_commit_fill` yolunu kullanır; gerçekleşme anında bakiye ya da pozisyon yetmezse emir `REJECTED` yapılır ve `reject_reason` kaydedilir.
Kanıt: `test_limit_stop_orders.py::test_limit_buy_creates_open_order_and_reserves_available_cash`, `test_limit_and_stop_validation_errors`, `test_limit_stop_filter_violations_and_open_sell_reservation`, `test_too_many_open_orders_limit_is_20`, `test_limit_order_idempotency`, `test_list_orders_and_cancel_own_vs_other_user`, `test_fill_open_order_limit_buy_matches_guide_formula`, `test_fill_open_order_limit_sell_and_stop_sell`, `test_fill_open_order_insufficient_position_marks_rejected`, `test_cancel_and_fill_race_is_mutually_exclusive` (10 tekrar).

**Eşzamanlılık:** Bakiyesi yalnızca 3 alıma yeten bir hesaba aynı anda 50 alım isteği gönderilir. Tam 3'ü başarılı olur ve bakiye eksiye düşmez. Benzer biçimde 10.000 USDT bakiyeli hesaba paralel 10 adet 3.000 USDT çekme isteğinde tam 3'ü geçer. Testler gerçek veritabanı bağlantılarıyla çalışır.
Kanıt: `test_concurrency.py::test_50_parallel_buys_exactly_3_succeed`, `test_account_transfers.py::test_10_parallel_withdrawals_never_overdraw`.

**Mutabakat:** `python -m app.reconcile` (`backend/app/reconcile.py`) altı değişmezi denetler: (1) nakit = `cash_entries` toplamı, (2) pozisyon = işlemlerin toplamı (eksik pozisyon satırı dahil `FULL OUTER JOIN`), (3) maliyet tutarlılığı (`cost_basis`), (4) sıfır miktarda sıfır maliyet (`cost_zero`), (5) her işlem için `trade_id` ile bağlı tek ve uyumlu nakit kaydı, işlemsiz `BUY`/`SELL` kaydı olmaması ve `DEPOSIT`/`WITHDRAW` kayıtlarında `trade_id`'nin kesinlikle `NULL` olması, (6) her `FILLED` emrin tam 1 `trade` kaydının bulunması ve `OPEN`/`CANCELLED`/`REJECTED` emirlerin hiç `trade` kaydının bulunmaması (`order_trade`). Her PR'da testlerle çalışır.
Kanıt: `test_reconcile.py`, `test_reconcile_costs.py`, `test_account_transfers.py::test_deposit_increases_balance_and_reconciles`, `test_limit_stop_orders.py::test_reconcile_detects_order_trade_mismatch`.

## 3. Güvenlik

| Konu | Uygulama | Kanıt |
|---|---|---|
| Şifre | Argon2id, ayrı 2 iş parçacıklı havuzda (event loop'u kilitlemez) | `test_auth_threads.py`, `backend/app/auth/router.py` |
| Oturum | İmzalı, süreli `httpOnly`, `SameSite=lax` çerez (`itsdangerous`, 7 gün); canlıda `COOKIE_SECURE=true` ile `Secure` | `test_login_sets_httponly_cookie_and_me_works`, `test_me_with_tampered_cookie_returns_401`, `backend/app/auth/router.py` |
| CSRF | Durum değiştiren isteklerde (`POST`/`PUT`/`PATCH`/`DELETE`) `Origin` kontrolü, yabancı köken 403 `BAD_ORIGIN` | `test_security.py::test_state_changing_requests_from_foreign_origin_are_rejected`, `test_account_transfers.py::test_foreign_origin_is_rejected_with_403` |
| Hız sınırı | Giriş: e-posta başına dakikada 5. Emir ve yatırma/çekme: hesap başına saniyede 5. Kayıt: genel dakikada 20. Hepsi 429 ve `Retry-After` | `test_rate_limit.py`, `test_register_limit.py`, `test_account_transfers.py::test_rate_limit_applies_per_account` |
| Yetki | Hesap istek gövdesinden seçilemez. Başkasının işlemi, emri ve alarmı 404 döner, var olup olmadığı sızmaz | `test_user_cannot_read_other_users_trade_by_id`, `test_account_cannot_be_chosen_by_request_body`, `test_limit_stop_orders.py::test_list_orders_and_cancel_own_vs_other_user` |
| Girdi | Sayılar string, en fazla 12 tam + 8 ondalık. 422 cevabı girdiyi geri göndermez. Gövde en fazla 64 KiB (`413 PAYLOAD_TOO_LARGE`) | `test_order_input_limits.py`, `test_request_limits.py`, `test_account_transfers.py::test_invalid_amounts_return_422_validation_error` |
| Ayarlar | `SECRET_KEY`, `FEE_RATE`, `PRICE_TOLERANCE`, `QUOTE_STALE_SECONDS`, `MARKET_SOURCE` açılışta doğrulanır | `test_config_validation.py`, `backend/app/config.py` |
| Demo betiği | Canlıda `COOKIE_SECURE=true` iken konteyner içi `http://` bağlantıda `httpx`'in `Secure` çerezi düşürmesini önlemek için `_keep_session` oturum çerezini açıkça taşır | `backend/app/seed_demo.py`, `test_seed_demo.py::test_secure_session_cookie_is_sent_over_plain_http` |
| Ağ (yerel / canlı) | Yerelde `docker-compose.yml` portları yalnızca `127.0.0.1`'e açık; canlıda `docker-compose.prod.yml` `db` ve `backend` portlarını `ports: !reset []` ile tamamen kapatır | `docker-compose.yml`, `docker-compose.prod.yml` |

### Canlı yayın mimarisi

Üretim dağıtımı tek bir Linux sunucusu (AWS EC2 Ubuntu 24.04, `eu-central-1`, `t3.small`) üzerinde `docker-compose.yml` + `docker-compose.prod.yml` ile çalışır (`deploy/README.md`).

- **Caddy 2 (`frontend`, `frontend/Dockerfile.prod`, `deploy/Caddyfile`):** Derlenmiş React SPA'yı `/srv` dizininden sunar ve dışarıya yalnızca `80` ve `443` (TCP + HTTP/3 UDP) portlarını açar. Genel alan adında (ör. `<Elastic-IP>.sslip.io`) otomatik Let's Encrypt HTTPS sertifikası alır (yerelde `tls internal`), güvenlik başlıklarını (`X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, HTTPS'te `Strict-Transport-Security: max-age=31536000`) ekler. `/api/*` isteklerini `/api` önekini silerek iç ağdaki `backend:8000` servisine, `/api/stream` (SSE) akışını ise tamponlama ve sıkıştırma olmadan (`flush_interval -1`) aktarır.
- **FastAPI (`backend`) ve PostgreSQL (`db`):** `docker-compose.prod.yml` içinde `ports: !reset []` ile dış dünyaya tamamen kapalıdır. `backend` tek işçi (`--workers 1`) ile çalışır ve `/ready` uç noktası üzerinden sağlık kontrolü (healthcheck) yapılır.
- **Kurulum ve gizli değerler (`deploy/setup.sh`):** `.env` dosyası yoksa `.env.example` üzerinden oluşturur; `openssl rand -hex` ile güçlü `SECRET_KEY` ve `POSTGRES_PASSWORD` üretir, `COOKIE_SECURE=true` ve `FRONTEND_ORIGIN=https://<SITE_ADDRESS>` yazar, dosya izinlerini `600` yapar ve mevcut `.env` dosyasını asla ezmez.

## 4. Para güvenliği listesi

- [x] Para ve miktar hiçbir yerde float değil: DB `NUMERIC(28,8)`, backend `Decimal(str)`, API string, frontend `decimal.js`.
- [x] Yuvarlama yalnızca `app/money.py`'de: 8 ondalık, `ROUND_HALF_EVEN`; miktar stepSize'a aşağı yuvarlanır.
- [x] Kayıtta bakiye tam `10000.00000000` ve tek `INITIAL` kaydı var (`test_register_creates_user_with_starting_cash`).
- [x] Bakiye ve pozisyon eksiye düşemez (DB `CHECK`); açık limit alım emirlerinin ayırdığı nakit çekme ve piyasa alımlarından düşülür (`test_available_cash_respects_open_limit_buy_orders`, `test_market_buy_cannot_spend_cash_reserved_by_open_limit_buy`).
- [x] İşlem ve nakit kayıtları silinemez, değiştirilemez (trigger).
- [x] Aynı emir veya para yatırma/çekme isteği iki kez işlenmez (idempotency + `UNIQUE`).
- [x] Fiyat yoksa ya da eskiyse piyasa emri reddedilir, açık limit/stop emri ve alarm tetiklenmez (`test_stale_quote`, `test_fill_open_order_limit_buy_matches_guide_formula`, `backend/app/triggers/engine.py`).
- [x] Açık emir iptali ile gerçekleşmesi aynı anda geldiğinde yalnızca biri kazanır (`test_cancel_and_fill_race_is_mutually_exclusive`).
- [x] Rehberdeki 4 adımlı örnek birebir tutar (`test_worked_example_cash_and_realized_pnl`).
- [x] 10 senaryolu para testi CI'da (`test_money_scenarios.py`, `tests/fixtures/scenarios.csv`).
- [x] Mutabakat 0 tutarsızlık veriyor (maliyet, `DEPOSIT`/`WITHDRAW` ve `order_trade` kontrolleri dahil).

## 5. Bilinen sınırlamalar (K1 alanı)

- Hız sınırı sayaçları bellekte tutulur. Uygulama tek worker (`--workers 1`) çalıştığı için doğrudur, birden fazla worker'da paylaşılmaz.
- Oturum çerezi durumsuzdur. Çıkış çerezi siler ama süresi dolmamış bir kopya 7 gün geçerli kalır.
- Giriş sınırı e-posta başınadır. Çok sayıda farklı e-postayla yapılan denemeler Argon2 havuzunu meşgul edebilir (havuz 2 iş parçacığıyla sınırlı).
- Bilinmeyen adres (404) ve yanlış yöntem (405) cevapları projenin hata biçiminde değil, framework'ün varsayılan biçiminde döner.
- Limit ve stop-zarar emirleri tek seferde (parçalı gerçekleşme olmadan) en iyi bid/ask fiyatından gerçekleşir; stop emri yalnızca satış yönündedir.
- Para yatırma ve çekme işlemleri simülasyondur; gerçek ödeme altyapısı yoktur.
