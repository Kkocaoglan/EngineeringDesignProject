# Kapı 2 · G14 (18 Ekim 2026) · v0.2.0 · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

## K1 maddeleri (kontrol eden: K2)
- [x] ★ Rehberdeki 4 adımlı örnek birim testinde birebir geçiyor. Kanıt: `test_order_service.py::test_worked_example_cash_and_realized_pnl` (#33, 13 Eki) — K2 yerel ortamında PostgreSQL 16 ile doğrulandı (`pytest -q`, yeşil) · Onay: K2 (Hatice)
- [x] ★ Yetersiz bakiye, eski fiyat, fiyat oynamasında DB'de yeni satır yok.
      Kanıt: `test_insufficient_funds`, `test_stale_quote`, `test_price_moved_more_than_tolerance`, `test_crash_before_commit_writes_nothing` — K2 yerel ortamında PostgreSQL 16 ile doğrulandı (`pytest -q`, yeşil) · Onay: K2 (Hatice)
- [x] ★ Aynı anahtarla iki istek tek işlem; aynı anahtar + farklı içerik 422.
      Kanıt: `test_same_key_twice_gives_one_trade_and_identical_response`, `test_same_key_in_parallel_gives_one_trade`, `test_orders_api.py::test_same_key_other_content_is_422` — K2 yerel ortamında PostgreSQL 16 ile doğrulandı (`pytest -q`, yeşil) · Onay: K2 (Hatice)
- [x] ★ trades / cash_entries UPDATE ve DELETE reddediliyor.
      Kanıt: `test_db_trading_tables.py::test_trades_cannot_be_updated`, `test_trades_cannot_be_deleted`, `test_cash_entries_cannot_be_updated_or_deleted` (#31) — K2 yerel ortamında PostgreSQL 16 ile doğrulandı (`pytest -q`, yeşil) · Onay: K2 (Hatice)

## K2 maddeleri (kontrol eden: K3)
- [ ] Butona 5 kez hızlı basınca tek işlem; her hata koduna Türkçe mesaj; geçmiş yenilemeden güncelleniyor. Kanıt: Playwright akışları (#61) ____ · Onay: K3 ____

## K1 notu
- Kapı 2 listesinde `kontrol eden: K1` olan K3 maddesi bulunmadığı için bu dosyada K1 onayı gerekmedi; K1 ve K2 maddelerine dokunulmadı.

## K2 notu
- Tüm K1 maddeleri K2 bilgisayarında gerçek PostgreSQL 16 üzerinde `pytest -q tests/test_order_service.py tests/test_orders_api.py tests/test_db_trading_tables.py` (K1 doğrulama paketinde toplam `67 passed`) ile çalıştırılarak onaylandı; K2 maddesine dokunulmadı.
