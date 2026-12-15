# Kapı 1 · G7 (11 Ekim 2026) · v0.1.0 · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

## K1 maddeleri (kontrol eden: K2)
- [ ] ★ Temiz klonda `docker compose up --build` çalışıyor. Kanıt: K2 kendi bilgisayarında dener, çıktı/ekran görüntüsü: ____ · Onay: K2 ____
- [ ] ★ Kayıtta bakiye tam `10000.00000000`, tek `INITIAL` kaydı, şifre `$argon2id$` ile başlıyor.
      Kanıt: `test_auth.py::test_register_creates_user_with_starting_cash`, `test_duplicate_register_leaves_single_account` (#19, 4 Eki) · Onay: K2 ____
- [ ] ★ CI main için zorunlu ve yeşil. Kanıt: branch protection (backend, frontend zorunlu) + son main CI linki ____ · Onay: K2 ____
- [ ] 409 / 401 durumları. Kanıt: `test_duplicate_email_returns_409`, `test_login_wrong_password_returns_401`, `test_me_without_cookie_returns_401` · Onay: K2 ____

## K3 maddeleri (kontrol eden: K1)
- [ ] ★ 5 sembolün fiyatı `/markets`'te ve ekranda saniyede bir güncelleniyor.
      Kanıt: #38 (15 Eki) `/markets` + `/stream`, ekran #40 (20 Eki). Hedef tarihten geç geçti. Onay: K1 ____
- [ ] İnternet 20 sn kesilip gelince yeniden bağlanıyor. Kanıt: `test_binance_reconnect.py` ____ · Onay: K1 ____

## K2 maddeleri (kontrol eden: K3)
- [ ] Rozet doğru renkte, telefon görünümü (375 px) bozuk değil. Kanıt: ekran görüntüsü ____ · Onay: K3 ____
