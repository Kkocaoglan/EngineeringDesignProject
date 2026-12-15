# Kapı 0 · G2 (6 Ekim 2026) · Başlangıç · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

- [ ] ★ `docs/api.md` donduruldu, üç kişinin onayı var.
      Kanıt: PR #119 (başlık DONDURULDU, değişiklik kaydı) ve PR'daki üç onay (`Kkocaoglan` yazar, `jomenay` ve `hatiiceennrr` APPROVED). İlgili issue: #2. Onay: K2 (Hatice) · K3 ____
- [ ] ★ Binance erişim testi sonucu yazılı, B planı kararı verildi.
      Kanıt: `docs/spike-binance.md` (#35, 15 Eki). Tek bilgisayar + okul ağı ile yapıldı, ekip kararıyla yeterli sayıldı.
      B planı: `MARKET_SOURCE=replay` (#62) ve `random` (#63). Onay: K1 ____
- [x] ★ Repo, main koruması, `.gitattributes`, CI dosyası yerinde.
      Kanıt: `814da36` (4 Eki) iskelet + `.gitattributes` + `.github/workflows/ci.yml`; main koruması: zorunlu kontroller `backend`, `frontend`, strict, 1 onay; son yeşil `main` CI: `https://github.com/Kkocaoglan/EngineeringDesignProject/actions/runs/49551978764` (`935773f`). Onay: K2 (Hatice) — `.gitattributes`, `.github/workflows/ci.yml` ve `main` yeşil CI doğrulandı
