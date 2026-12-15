# Kapı 1 · G7 (11 Ekim 2026) · v0.1.0 · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

## K1 maddeleri (kontrol eden: K2)
- [x] ★ Temiz klonda `docker compose up --build` çalışıyor. Kanıt: K2 geçici yeni bir klasöre sıfırdan `git clone` + `cp .env.example .env` + boş volume (`docker compose -p edp_clean_test up -d --build`) ile ~55 sn'de kurdu: `db` (healthy), `backend` (healthy), `frontend` (Up, `http://localhost:5173` HTTP 200), `/health` `{"status":"ok"}`, `python -m app.reconcile` → `0 hesap denetlendi · 0 tutarsızlık` (`hafta-3.md`'deki `8 hesap` çıktısı mevcut geliştirme ortamından ayrı olarak alınmıştır) · Onay: K2 (Hatice)
- [x] ★ Kayıtta bakiye tam `10000.00000000`, tek `INITIAL` kaydı, şifre `$argon2id$` ile başlıyor.
      Kanıt: `test_auth.py::test_register_creates_user_with_starting_cash`, `test_duplicate_register_leaves_single_account` (#19, 4 Eki) — K2 yerel ortamında PostgreSQL 16 ile `pytest -q tests/test_auth.py` çalıştırılarak doğrulandı (yeşil) · Onay: K2 (Hatice)
- [x] ★ CI main için zorunlu ve yeşil. Kanıt: branch protection (`backend`, `frontend` zorunlu) + son `main` CI linki `https://github.com/Kkocaoglan/EngineeringDesignProject/actions/runs/49551978764` (`935773f`, `success`) · Onay: K2 (Hatice)
- [x] 409 / 401 durumları. Kanıt: `test_duplicate_email_returns_409`, `test_login_wrong_password_returns_401`, `test_me_without_cookie_returns_401` — K2 yerel ortamında PostgreSQL 16 ile `pytest -q tests/test_auth.py` çalıştırılarak doğrulandı (yeşil) · Onay: K2 (Hatice)

## K3 maddeleri (kontrol eden: K1)
- [x] ★ 5 sembolün fiyatı `/markets`'te ve ekranda saniyede bir güncelleniyor.
      Kanıt: #38 (15 Eki) `/markets` + `/stream`, ekran #40 (20 Eki) (`frontend/src/hooks/useLiveStream.ts`, `frontend/src/pages/Market.tsx`); `backend/tests/test_markets_api.py::test_get_markets_returns_all_configured_symbols`, `backend/tests/test_stream_api.py::test_generate_stream_events_connected`, `test_stream_endpoint_headers`; canlı 10 dk ölçüm `docs/kabul/3.15-gecikme-ve-kesinti-olcumu.md` (5 sembol, 600 SSE `quote` olayı, ort. `1000.9 ms` aralık, `0` bayatlama aşımı). Hedef tarihten geç geçti. Onay: K1 (Kayahan) — `test_markets_api.py`, `test_stream_api.py` ve `3.15-gecikme-ve-kesinti-olcumu.md` ile 5 sembolün 1 sn aralıklı canlı yayını doğrulandı
- [x] İnternet 20 sn kesilip gelince yeniden bağlanıyor. Kanıt: `backend/tests/test_binance_reconnect.py::test_run_forever_reconnects_with_exponential_backoff`, `test_run_forever_stops_on_cancellation`; `backend/tests/test_outage_recovery.py::test_binance_provider_configures_ping_and_recovers_from_half_open_timeout`, `test_outage_closes_orders_and_reconnect_reopens_them`; gerçek Docker ağ kesintisi kaydı `docs/kabul/3.12-replay-ve-kesinti-testi.md` (`5.38 sn` kapanma, `15.48 sn` otomatik toparlanma) · Onay: K1 (Kayahan) — `test_binance_reconnect.py`, `test_outage_recovery.py` ve `3.12` gerçek kesinti kaydıyla otomatik yeniden bağlanma doğrulandı

## K2 maddeleri (kontrol eden: K3)
- [x] Rozet doğru renkte, telefon görünümü (375 px) bozuk değil. Kanıt: `frontend/src/components/Navbar.tsx` (`data-testid="replay-banner"` turuncu uyarı bandı), `frontend/src/pages/Market.tsx` (`HEALTHY`/`DOWN` rozeti ve `tradeable` kilidi), `frontend/e2e/flows.e2e.ts` `Akış 7: 375 px mobil genişlikte hiçbir sayfada yatay taşma olmaması (TH6)` + `Akış 9–12` (CI koşusu: https://github.com/Kkocaoglan/EngineeringDesignProject/actions/runs/49550714166 — Playwright `14 passed, 1 skipped`; yerelde `npx vitest run`: `47 passed`) · Onay: K3 (Mehmet Arda Kırat) — `Akış 7` (375 px) ve `Akış 9–12` CI + `Navbar.tsx`/`Market.tsx` rozet kontrolüyle doğrulandı

## K1 notu
- K3 ★ canlı fiyat/SSE maddesi `test_markets_api.py`, `test_stream_api.py`, `useLiveStream.ts`/`Market.tsx` ve `docs/kabul/3.15-gecikme-ve-kesinti-olcumu.md` (ort. `1000.9 ms` SSE aralığı, 5 sembol) kanıtlarıyla onaylandı.
- K3 yeniden bağlanma maddesi `test_binance_reconnect.py`, `test_outage_recovery.py` ve `docs/kabul/3.12-replay-ve-kesinti-testi.md` (`15.48 sn` otomatik toparlanma) kanıtlarıyla onaylandı.

## K2 notu
- K1 maddeleri K2 bilgisayarında yeni bir klasöre temiz `git clone` + `.env.example` + boş volume (`docker compose -p edp_clean_test up -d --build`, ~55 sn, `reconcile` `0 hesap / 0 tutarsızlık`), gerçek PostgreSQL 16 üzerinde `pytest -q tests/test_auth.py` ve son `main` CI koşusu (`runs/49551978764`) ile doğrulandı; K2 ve K3 maddelerine dokunulmadı.
