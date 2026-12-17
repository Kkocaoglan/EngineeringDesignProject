# Kapı 4 · G24–G28 · v1.0.0 · Teslim · Sonuç: ____

Kural (Ek Rehber v1.1 §7): maddeyi sahibi değil çapraz inceleyen onaylar (K1 → K2, K2 → K3, K3 → K1).
★ maddeler bloklayıcıdır. Kanıt: test adı, CI linki, ekran görüntüsü ya da komut çıktısı.
Bu dosyayı K1 kanıtlarla hazırladı; "onay" alanlarını kontrol eden kişi doldurur.
Tarihler gerçek birleşme tarihleridir; geç geçen maddeler olduğu gibi yazıldı.

- [x] ★ 10 senaryo CI'da yeşil (scenarios.csv). Kanıt: `test_money_scenarios.py` (#112, #94; `test_scenarios_csv_has_ten_distinct_scenarios` + 10 parametreli `test_money_accuracy_scenario`) + CI linki https://github.com/Kkocaoglan/EngineeringDesignProject/actions/runs/49592688611 (`1f70085`, backend `pytest -q`: `450 passed`) · Onay: K1 (Kayahan) — `scenarios.csv` 10 senaryo, testler filtresiz `pytest -q` adımında yeşil
- [ ] ★ Ekibin üç üyesi de temiz klonda yalnızca README ile 15 dakikada kurdu.
      Kanıt: kişi başına süre ve notlar — K1 (Kayahan: 27 sn — yeni `git clone` + `.env.example` + boş volume; `/health` ok, `/ready` `{"db":"ok","market":"HEALTHY","symbols_open":12}`, `localhost:5173` hazır, `reconcile`: `0 hesap denetlendi · 0 tutarsızlık`; Docker imaj önbelleği sıcaktı) · K2 (Hatice: ~55 sn / ~1 dk — yeni `git clone` + `.env.example` + boş volume; `db`/`backend` healthy, `/health` ok, `localhost:5173` HTTP 200, `reconcile`: `0 hesap · 0 tutarsızlık`; Docker imaj önbelleği sıcaktı) · K3 (Mehmet Arda: 73 sn / ~1 dk 13 sn — yeni `git clone` + `.env.example` + boş volume; `db`/`backend` healthy, `/health` `{"status":"ok"}`, `/ready` `{"db":"ok","market":"HEALTHY","symbols_open":5}`, `localhost:5173` HTTP 200, `reconcile`: `0 hesap denetlendi · 0 tutarsızlık`; GitHub Codespaces, soğuk Docker imaj önbelleği) · Onay: K2 ____
      Not: Rehberde (Ek v1.1 §7, TH4) "ekip dışı biri" yazıyor. Ekip kararıyla (15 Ara) bu şart, üç üyenin her birinin
      yeni bir `git clone`, `.env.example`'dan üretilen `.env` ve boş veritabanıyla, README dışında yardım almadan kurması olarak uygulandı.
- [ ] ★ Demo provası 8 dakikanın altında, `v1.0.0` etiketinden ve `seed_demo` ile. Kanıt: süre ____, senaryo #93, etiket #89 · Onay: K1 ____
- [ ] Rapor tek dosyada, yazarlar belli; `saatler.md` dolu; bilinen sınırlamalar yazılı. Kanıt: #98 · Onay: K2 ____
