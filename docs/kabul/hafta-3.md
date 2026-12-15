# Kapı 3 · G21 (25 Ekim 2026) · v0.3.0 · Özellik dondurma · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

## K1 maddeleri (kontrol eden: K2)
- [ ] ★ 50 paralel istek testi 10 kez üst üste geçiyor (gerçek bağlantılarla).
      Kanıt: `test_concurrency.py::test_50_parallel_buys_exactly_3_succeed` (#52, 18 Eki) + 10 tekrar çıktısı:
      `for i in $(seq 10); do pytest -q tests/test_concurrency.py || break; done` çıktısı ____ · Onay: K2 ____
- [ ] ★ Mutabakat 0 tutarsızlık. Kanıt: `python -m app.reconcile` çıktısı ____, `test_reconcile.py::test_mixed_scenario_leaves_zero_inconsistencies`, `test_reconcile_costs.py` (#56, #102) · Onay: K2 ____
- [ ] Giriş sınırında 429. Kanıt: `test_rate_limit.py::test_login_is_limited_to_5_per_minute_per_email` (#53) · Onay: K2 ____

## K3 maddeleri (kontrol eden: K1)
- [ ] ★ İnternet kesme testi: emirler kapanıyor, gelince açılıyor, süreler kayıtlı. Kanıt: PR #109 (#50) — açık · Onay: K1 ____
- [ ] ★ Yedek al → sil → geri yükle → mutabakat 0 en az bir kez denendi. Kanıt: PR #110 (#51), `docs/kabul/3.13-yedek-geri-yukleme.md` — açık · Onay: K1 ____
- [ ] ★ `MARKET_SOURCE=replay` ve `random` internetsiz çalışıyor, ekranda bant var. Kanıt: #62, #63, bant #60 · Onay: K1 ____
- [ ] Grafikler dolu geliyor. Kanıt: #66 mumlar, #77 portföy geçmişi; replay/random mumları PR #114 (#72) — açık · Onay: K1 ____

## K2 maddeleri (kontrol eden: K3)
- [ ] 4 Playwright akışı yerelde yeşil. Kanıt: #61 çıktısı ____ (CI'a ekleme: #74) · Onay: K3 ____
