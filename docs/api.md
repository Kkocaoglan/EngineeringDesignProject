# API Sözleşmesi (DONDURULDU — Kapı 0, #2)

Sözleşme G2 toplantısında (6 Ekim 2026) üç kişi tarafından kabul edildi. Bundan sonra her
değişiklik ayrı PR'da yapılır, bu dosya ile `docs/openapi.json` birlikte güncellenir ve PR üç
kişinin onayıyla birleşir. Yapılan değişiklikler dosyanın sonundaki "Değişiklik kaydı"nda.

Kurallar:
- Tüm para ve miktar alanları STRING'dir: "1001.10010000"
- Tüm zamanlar ISO 8601, UTC: "2026-10-12T14:03:22.123Z"
- Hata biçimi: {"error": {"code": "INSUFFICIENT_FUNDS", "message": "..."}}
- Tarayıcı istekleri /api ön ekiyle gider (Vite proxy kaldırır): /api/auth/login → /auth/login
- Durum değiştiren isteklerde (POST/PUT/PATCH/DELETE) Origin başlığı uygulamanın kendi adresi
  değilse → 403 BAD_ORIGIN (CSRF koruması)
- İstek sınırı aşılırsa → 429 TOO_MANY_REQUESTS + "Retry-After: <saniye>" başlığı
- Doğrulama hatasında (eksik/geçersiz alan) → 422 VALIDATION_ERROR (alan adlarını ve nedeni
  döner; gönderilen girdi değerlerini asla yansıtmaz)
- İstek gövdesi sınırı (varsayılan 64 KiB, `MAX_BODY_BYTES`) aşılırsa → 413 PAYLOAD_TOO_LARGE

## Sistem
GET /health → 200 {"status":"ok"}
GET /ready  → 200 {"db":"ok","market":"HEALTHY","symbols_open":12} | 503

## Kimlik (K1)
POST /auth/register {email, password, username?} → 201 {id, email, username}
                                                  username opsiyonel (verilmezse null): 3–32 karakter, İngilizce harf/rakamla başlar, A-Za-z0-9_.- içerir, büyük/küçük harf duyarsız benzersiz
                                                → 409 EMAIL_TAKEN | USERNAME_TAKEN
                                                → 422 doğrulama hatası (şifre en az 8 karakter, en az 1 harf ve 1 rakam; geçersiz kullanıcı adı)
                                                → 429 TOO_MANY_REQUESTS (genel — tüm istemciler için toplam dakikada en fazla 20 kayıt, ayarlanabilir)
POST /auth/login    {email, password}           → 200 {id, email, username} + httpOnly çerez "session"
                                                → 401 INVALID_CREDENTIALS
                                                → 429 TOO_MANY_REQUESTS (e-posta başına dakikada 5 deneme)
POST /auth/logout                               → 204 (çerez silinir)
GET  /me                                        → 200 {id, email, username, cash, available_cash} · 401 NOT_AUTHENTICATED
       available_cash = cash − açık LIMIT BUY emirlerinin ayırdığı tutar (quantity × limit_price × (1 + fee_rate))

## Cüzdan: sanal para yatırma / çekme (K1) — simülasyon, gerçek ödeme yok
POST /account/deposit    Header: Idempotency-Key: <uuid>   Body: {"amount":"500.00000000"}
POST /account/withdraw   Header: Idempotency-Key: <uuid>   Body: {"amount":"200.00000000"}
→ 201 {"entry_id","kind":"DEPOSIT|WITHDRAW","amount","cash_after","created_at"}
→ 422 VALIDATION_ERROR (amount <= 0, 1000000'dan büyük, 12 tam + 8 ondalıktan uzun)
→ 422 INSUFFICIENT_FUNDS (çekilen > available_cash)
→ 422 IDEMPOTENCY_KEY_REUSED (aynı anahtar, farklı tutar)
       Aynı anahtar + aynı tutar → ilk cevap aynen döner, ikinci kayıt yazılmaz.
→ 429 TOO_MANY_REQUESTS (hesap başına emirlerle aynı sınır)
GET /account/transfers → 200 [{"entry_id","kind","amount","created_at"}]   (en yeni önce, en fazla 50)

## Piyasa (K3)
GET /markets
→ [{"symbol":"BTCUSDT","bid":"100000.00000000","ask":"100010.00000000","spread":"10.00000000",
    "received_at":"...","tradeable":true,"step_size":"0.00001000","min_qty":"0.00001000",
    "min_notional":"5.00000000","fee_rate":"0.00100000"}]
    step_size, min_qty, min_notional assets tablosundan (kayıt yoksa null), fee_rate FEE_RATE ayarından gelir.
GET /markets/{symbol}/candles?limit=300   (1m mumlar, open_time artan sırada; limit 1–500)
→ 200 [{"open_time":"...","open":"...","high":"...","low":"...","close":"..."}]
→ 404 SYMBOL_NOT_FOUND · 422 geçersiz limit

## Emir (K1)
POST /orders
Header: Idempotency-Key: <uuid>   (her form açılışında yeni; tekrar denemede AYNI anahtar)
Body: {"symbol":"BTCUSDT","side":"BUY","quantity":"0.01","expected_price":"100010.00"}
      quantity ve expected_price STRING (JSON sayı gönderilirse 422). expected_price opsiyonel,
      K2 her zaman önizlemedeki ask (alış) / bid (satış) değerini gönderir.
      quantity ve expected_price en fazla 12 tam, 8 ondalık hane kabul eder (yalnızca ASCII rakamlar; uymazsa 422).
      Tutar ile alım: quantity yerine "quote_amount":"100" (USDT, string) gönderilebilir; yalnızca
      MARKET BUY için geçerlidir ve quantity ile birlikte gönderilemez (ikisinden tam biri zorunlu).
      Miktar, fiyat alındıktan sonra hesaplanır: stepSize'a aşağı yuvarlanır, tutar + komisyon
      quote_amount'u aşmaz; cevaptaki quantity gerçekleşen miktardır. SELL, LIMIT, STOP ile
      gönderilirse ya da ikisi birden/hiçbiri yoksa 422 VALIDATION_ERROR; minNotional altı
      422 FILTER_VIOLATION, bakiye yetmezse 422 INSUFFICIENT_FUNDS.
      Miktar stepSize'a AŞAĞI yuvarlanır; cevaptaki quantity gerçekleşen miktardır.
→ 201 {"order_id":"...","trade_id":"...","symbol":"BTCUSDT","side":"BUY",
       "fill_price":"100010.00000000","quantity":"0.01000000","fee":"1.00010000",
       "cash_after":"8998.89990000",
       "quote":{"bid":"100000.00000000","ask":"100010.00000000","received_at":"2026-10-12T14:03:22.123Z"}}
       Aynı anahtar + aynı içerik tekrar gelirse: aynı 201 cevabı birebir (yeni işlem yapılmaz).
→ 400 IDEMPOTENCY_KEY_REQUIRED | IDEMPOTENCY_KEY_INVALID
→ 401 NOT_AUTHENTICATED
→ 409 QUOTE_STALE (taze fiyat yok) | PRICE_MOVED (fiyat aleyhe PRICE_TOLERANCE'tan fazla oynadı)
→ 422 INSUFFICIENT_FUNDS | INSUFFICIENT_POSITION | FILTER_VIOLATION | DEPTH_EXCEEDED
      | IDEMPOTENCY_KEY_REUSED (aynı anahtar, farklı içerik)
      MARKET SELL'de kullanılabilir miktar = eldeki miktar − açık LIMIT/STOP satış emirlerindeki miktar;
      fazlası 422 INSUFFICIENT_POSITION (açık satış emrinin rezerve ettiği coin piyasa emriyle satılamaz).
→ 429 TOO_MANY_REQUESTS (hesap başına saniyede 5 emir)
      Reddedilen emirde veritabanında hiçbir şey değişmez.

GET /trades?limit=50&cursor=...   (en yeniden eskiye; limit 1–100; cursor en fazla 200 karakter)
→ 200 {"items":[{"id","order_id","symbol","side","quantity","price","notional","fee",
                 "realized_pnl","bid","ask","quote_received_at","created_at","source"}],
       "next_cursor":"..." | null}
       source: live | replay | random; işlem anındaki MARKET_SOURCE.
→ 400 BAD_CURSOR · 401 NOT_AUTHENTICATED · 422 geçersiz limit veya >200 karakter cursor

GET /trades/{trade_id}            (tek işlem; yukarıdaki items[] elemanıyla aynı biçim)
→ 200 {...} · 401 NOT_AUTHENTICATED
→ 404 TRADE_NOT_FOUND (yok YA DA başka kullanıcıya ait; ikisi aynı cevabı alır, numara sızmaz)
→ 422 trade_id bir UUID değil

Fiyat kaynağı (K1 ↔ K3): backend/app/orders/quotes.py
  get_tradeable_quote(symbol) -> Quote(symbol, bid, ask, bid_qty, ask_qty, received_at)
  Taze değilse QuoteStale fırlatır. K3 bağlayana kadar varsayılan kaynak her emri 409 QUOTE_STALE
  ile reddeder (uydurma fiyat yok).

### Limit ve stop-zarar emir (K1)
POST /orders gövdesine isteğe bağlı alanlar: "type":"MARKET|LIMIT|STOP", "limit_price", "stop_price" (string)
- type verilmezse MARKET; yukarıdaki davranış hiç değişmez.
- LIMIT: limit_price zorunlu, BUY ya da SELL. STOP: stop_price zorunlu, yalnızca SELL (stop-zarar);
  STOP + BUY → 422 VALIDATION_ERROR.
LIMIT/STOP → 201 {"order_id","status":"OPEN","type","side","symbol","quantity","limit_price","stop_price","created_at"}
→ 422 INSUFFICIENT_FUNDS (LIMIT BUY: quantity × limit_price × (1 + fee_rate) > available_cash)
→ 422 INSUFFICIENT_POSITION (SELL: quantity > eldeki miktar − açık satış emirlerindeki miktar)
→ 422 FILTER_VIOLATION (tutar limit_price ya da stop_price ile hesaplanır)
→ 422 TOO_MANY_OPEN_ORDERS (hesap başına en fazla 20 açık emir)
GET /orders?status=OPEN|FILLED|CANCELLED|REJECTED   (varsayılan OPEN) → 200 [emir]
emir = {"order_id","status","type","side","symbol","quantity","limit_price","stop_price",
        "reject_reason","trade_id","created_at","updated_at"}
DELETE /orders/{order_id} → 200 {emir, status:"CANCELLED"}
                          → 404 ORDER_NOT_FOUND (yoksa ya da başkasınınsa; ikisi aynı cevap)
                          → 409 ORDER_NOT_OPEN
Gerçekleşme (yalnızca taze fiyatla, tamamı birden, parçalı yok):
  LIMIT BUY  ask <= limit_price → o anki ask · LIMIT SELL bid >= limit_price → o anki bid
  STOP SELL  bid <= stop_price  → o anki bid
  O anda para ya da coin yetmezse status REJECTED, reject_reason = INSUFFICIENT_FUNDS | INSUFFICIENT_POSITION.

## Fiyat alarmı (K3)
POST /alerts {"symbol","direction":"ABOVE|BELOW","price"} → 201 alarm
alarm = {"id","symbol","direction","price","status":"ACTIVE|TRIGGERED|CANCELLED","created_at",
         "triggered_at","triggered_price"}
→ 422 TOO_MANY_ALERTS (hesap başına en fazla 20 aktif) · 422 FILTER_VIOLATION (bilinmeyen sembol)
GET /alerts → 200 [alarm]   (önce aktifler, sonra son 20 tetiklenen)
DELETE /alerts/triggered → 200 {"cleared": N} (kullanıcının kendi TRIGGERED alarmlarını CANCELLED yaparak listeden temizler; ACTIVE alarmlara ve başka kullanıcılara dokunmaz, idempotent)
DELETE /alerts/{id} → 200 {alarm, status:"CANCELLED"} · 404 ALERT_NOT_FOUND · 409 ALERT_NOT_ACTIVE (yalnızca ACTIVE alarm iptal edilir; tekil tetiklenen alarmda 409)
Tetiklenme: ABOVE için bid >= price, BELOW için bid <= price; yalnızca taze fiyatla ve bir kez.

## Portföy (K3)
GET /portfolio
→ {"cash":"...","equity":"...","realized_pnl":"...","unrealized_pnl":"...","valued_at":"...",
   "positions":[{"symbol":"BTCUSDT","quantity":"...","avg_cost":"...","market_value":"...","unrealized_pnl":"..."}],
   "net_deposits":"...","stale":false}
   net_deposits = INITIAL + DEPOSIT − WITHDRAW; para yatırmak kâr sayılmaz.
   stale: en az bir açık pozisyon bayat (bellekteki son) fiyatla değerlendiyse true, aksi halde false.
GET /portfolio/history?range=1d   (range: 1h|1d|7d|30d; taken_at artan sırada)
→ 200 [{"taken_at":"...","equity":"..."}]
→ 401 NOT_AUTHENTICATED · 422 geçersiz range

## Canlı yayın (K3)
GET /stream (SSE)
event: quote             data: [{symbol, bid, ask, received_at}, ...]   (saniyede 1)
event: market_status     data: {state: "HEALTHY|DOWN", source: "live|replay|random", symbols_closed: [...]}   (açılışta + durum değişince tekrar gönderilir)
event: portfolio_updated data: {GET /portfolio biçimi}   (saniyede 1 + işlem sonrası)
event: alert_triggered   data: {alarm}   (yalnızca sahibine)
event: order_updated     data: {emir}    (FILLED, REJECTED, CANCELLED olunca; yalnızca sahibine)

## Değişiklik kaydı (dondurma sonrası)
| Tarih | PR | Değişiklik |
|---|---|---|
| 13 Eki | #34 | `POST /orders`: Idempotency-Key kuralı, `quantity`/`expected_price` string; `GET /trades` cevabı |
| 19 Eki | #53 | 403 BAD_ORIGIN ve 429 kuralları; `GET /trades/{trade_id}` |
| 21 Eki | #54 | `market_status` açılışta ve durum değişince gönderiliyor |
| 27 Eki | #62 | `market_status.source` alanı (live, replay) |
| 11 Kas | #63 | `source` değerlerine `random` eklendi |
| 14 Ara | #66 | `GET /markets/{symbol}/candles` ayrıntıları (limit 1–500, 404, 422) |
| 14 Ara | #104 | `GET /trades` elemanlarına `source` |
| 14 Ara | #99 | Sayı alanlarında 12 tam + 8 ondalık hane sınırı |
| 14 Ara | #101 | `cursor` en fazla 200 karakter, 400 BAD_CURSOR |
| 14 Ara | #76 | Kayıt ucunda genel 429 sınırı |
| 14 Ara | #100 | 422 VALIDATION_ERROR biçimi, 413 PAYLOAD_TOO_LARGE |
| 14 Ara | #77 | `GET /portfolio/history` range değerleri ve hata kodları |
| 15 Ara | #122 | Cüzdan (yatırma/çekme), `available_cash`, limit/stop emir, fiyat alarmı, yeni SSE olayları, `net_deposits` |
| 15 Ara | #136 | `DELETE /alerts/{id}`: aktif olmayan alarm için 409 ALERT_NOT_ACTIVE |
| 16 Ara | #71 | `GET /markets`: `step_size`, `min_qty`, `min_notional` (assets tablosundan, yoksa `null`) ve `fee_rate` alanları eklendi |
| 16 Ara | #70 | `GET /portfolio` ve SSE `portfolio_updated`: bayat fiyatla değerleme durumu için `stale: bool` eklendi |
| 17 Ara | #184 | Kayıtta isteğe bağlı `username` (`UserOut`/`MeOut` yanıtlarında `username`, `409 USERNAME_TAKEN`) ve şifre gücü doğrulaması (en az 1 harf + 1 rakam) eklendi |
| 17 Ara | #187 | `DELETE /alerts/triggered`: kullanıcının tetiklenen fiyat alarmlarını temizleme ucu eklendi |
