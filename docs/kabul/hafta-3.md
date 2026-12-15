# Kapı 3 · G21 (25 Ekim 2026) · v0.3.0 · Özellik dondurma · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

## K1 maddeleri (kontrol eden: K2)
- [x] ★ 50 paralel istek testi 10 kez üst üste geçiyor (gerçek bağlantılarla).
      Kanıt: `test_concurrency.py::test_50_parallel_buys_exactly_3_succeed` (#52, 18 Eki) + 10 tekrar çıktısı:
      `for i in 1..10; do pytest -q tests/test_concurrency.py; done` → **10/10 tekrar yeşil** (her tekrarda `10 passed`, toplam 100/100; gerçek PostgreSQL 16, `DB_POOL=null`) · Onay: K2 (Hatice)
- [x] ★ Mutabakat 0 tutarsızlık. Kanıt: `docker compose exec backend python -m app.reconcile` çıktısı: `8 hesap denetlendi · 0 tutarsızlık`; ayrıca `test_reconcile.py::test_mixed_scenario_leaves_zero_inconsistencies` ve `test_reconcile_costs.py` (#56, #102) yerelde PostgreSQL 16 ile yeşil · Onay: K2 (Hatice)
- [x] Giriş sınırında 429. Kanıt: `test_rate_limit.py::test_login_is_limited_to_5_per_minute_per_email` (#53) — K2 yerel ortamında PostgreSQL 16 ile doğrulandı (`pytest -q`, yeşil) · Onay: K2 (Hatice)

## K3 maddeleri (kontrol eden: K1)
- [x] ★ İnternet kesme testi: emirler kapanıyor, gelince açılıyor, süreler kayıtlı. Kanıt: PR #109 (#50) `main`'de; `docs/kabul/3.12-replay-ve-kesinti-testi.md` (ve `docs/kabul/3.15-gecikme-ve-kesinti-olcumu.md` §2): `5.38 sn` içinde `409 QUOTE_STALE` + `DOWN` (`trades` değişmedi), `15.48 sn` içinde otomatik toparlanma + `201 Created`; `scripts/outage_test.py`, `backend/tests/test_outage_recovery.py::test_outage_closes_orders_and_reconnect_reopens_them`, `test_binance_provider_configures_ping_and_recovers_from_half_open_timeout` · Onay: K1 (Kayahan) — `3.12-replay-ve-kesinti-testi.md` ölçümleri (`5.38 sn` / `15.48 sn`), `scripts/outage_test.py` ve `test_outage_recovery.py` ile doğrulandı
- [x] ★ Yedek al → sil → geri yükle → mutabakat 0 en az bir kez denendi. Kanıt: PR #110 (#51) `main`'de; `docs/kabul/3.13-yedek-geri-yukleme.md` (`ops/backup.sh` + `ops/restore.sh` gerçek denemesi: `4 hesap denetlendi · 0 tutarsızlık`, `/ready` HTTP 200, bozuk yedek koruma testleri); `backend/tests/test_ready.py::test_ready_returns_200_healthy_with_all_symbols_open`, `test_ready_returns_200_with_partial_symbols_and_down_when_stale`, `test_ready_returns_503_when_db_is_unavailable` · Onay: K1 (Kayahan) — `3.13-yedek-geri-yukleme.md`, `ops/backup.sh`, `ops/restore.sh` ve `test_ready.py` ile 0 tutarsızlık ve geri yükleme doğrulandı
- [x] ★ `MARKET_SOURCE=replay` ve `random` internetsiz çalışıyor, ekranda bant var. Kanıt: #62 (`backend/tests/test_replay_provider.py::test_replay_provider_with_quote_guard_offline_healthy_and_stale`, `test_replay_provider_with_sse_stream_offline`, `backend/tests/test_outage_recovery.py::test_replay_mode_end_to_end_order_and_replay_status`, `docs/kabul/3.12-replay-ve-kesinti-testi.md` §1), #63 (`backend/tests/test_random_walk.py::test_random_walk_run_and_quote_guard_integration`, `test_random_walk_cancellation_and_guard_state`, `test_get_market_provider_returns_random_walk_when_configured`), bant #60 (`frontend/src/components/Navbar.tsx` `data-testid="replay-banner"` + `frontend/src/hooks/useLiveStream.ts::useMarketSource`) · Onay: K1 (Kayahan) — `test_replay_provider.py`, `test_random_walk.py`, `test_outage_recovery.py` ve `Navbar.tsx` turuncu bant koduyla doğrulandı
- [x] Grafikler dolu geliyor. Kanıt: #66 mumlar (`backend/tests/test_candles.py::test_sync_candles_loads_300_candles_and_tolerates_partial_error`, `test_kline_stream_updates_store_from_local_fake_binance`, `test_get_market_candles_api_success_limit_and_errors`), #77 portföy geçmişi (`backend/tests/test_portfolio_history.py::test_snapshot_records_equity_for_cash_and_open_positions`, `test_portfolio_history_filters_by_range_and_sorts_mixed_inserts`, `test_portfolio_history_downsamples_7d_and_30d_with_date_bin`), replay/random mumları PR #114 (#72) `main`'de (`backend/app/main.py` lifespan bağlantısı + `backend/tests/test_candles_followup.py::test_replay_mode_populates_candles_endpoint`, `test_random_mode_populates_candles_endpoint`, `test_lifespan_wires_quote_store_to_candle_store_for_replay_and_random`), arayüz `frontend/src/pages/Portfolio.tsx` · Onay: K1 (Kayahan) — `test_candles.py`, `test_candles_followup.py`, `test_portfolio_history.py` ve `Portfolio.tsx` ile mum ve portföy grafikleri doğrulandı

## K2 maddeleri (kontrol eden: K3)
- [ ] 4 Playwright akışı yerelde yeşil. Kanıt: #61 çıktısı ____ (CI'a ekleme: #74) · Onay: K3 ____

## K1 notu
- Kesinti (3.12, PR #109) ve yedek/geri yükleme (3.13, PR #110) maddeleri `docs/kabul/3.12-replay-ve-kesinti-testi.md`, `docs/kabul/3.13-yedek-geri-yukleme.md`, `ops/backup.sh`, `ops/restore.sh`, `test_outage_recovery.py` ve `test_ready.py` kanıtlarıyla onaylandı.
- `replay`/`random` internetsiz çalışma + bant ve mum/portföy grafikleri (PR #114 dahil) `test_replay_provider.py`, `test_random_walk.py`, `Navbar.tsx`, `test_candles.py`, `test_candles_followup.py`, `test_portfolio_history.py` ve `Portfolio.tsx` kanıtlarıyla onaylandı.

## K2 notu
- K1 maddeleri K2 bilgisayarında gerçek PostgreSQL 16 üzerinde 10 tekrarlı `pytest -q tests/test_concurrency.py` (10/10, her tekrarda `10 passed`), canlı `python -m app.reconcile` (`8 hesap denetlendi · 0 tutarsızlık`) ve `test_reconcile.py`/`test_reconcile_costs.py`/`test_rate_limit.py` (toplam `67 passed` paketi içinde) çalıştırılarak onaylandı; K2 ve K3 maddelerine dokunulmadı.
