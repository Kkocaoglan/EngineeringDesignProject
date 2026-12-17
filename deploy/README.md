# Canliya Alma Rehberi (AWS EC2 · Ubuntu 24.04)

Bu rehber, uygulamayi tek bir AWS EC2 sunucusunda otomatik HTTPS (Caddy 2) ile sifirdan ayaga kaldirmak icin adim adim hazirlandi.

> **Hizli Terraform secenegi:** AWS Konsolu'ndan elle sunucu acmak yerine EC2, Elastic IP, Security Group ve SSH anahtarini tek komutla kurmak istersen [Terraform rehberine](terraform/README.md) bakabilirsin (`eu-north-1` Stockholm dahil desteklenir).

Mimari ozet:

- **Caddy 2 (`frontend`)**: Disariya yalnizca `80` ve `443` portlarini acar, otomatik HTTPS sertifikasi alir, derlenmis React arayuzunu sunar, `/api/*` isteklerini basindaki `/api` kismini silerek `backend:8000` servisine iletir ve `/api/stream` (SSE) canli fiyat akisini tamponlamadan aktarir.
- **FastAPI (`backend`)**: Disariya kapali, tek isci (`--workers 1`) ile calisir.
- **PostgreSQL (`db`)**: Disariya tamamen kapali.

---

## 1. AWS Konsolunda Sunucu Acma (Adim Adim)

1. AWS Console'a giris yap.
2. Sag ust koseden bolgeyi **Europe (Frankfurt) — `eu-central-1`** sec. (Yanlis bolgede acma.)
3. Ust arama cubuguna **EC2** yaz ve **EC2** servisine gir.
4. Sol menuden **Instances** -> turuncu **Launch instances** butonuna tikla.
5. **Name and tags**: Sunucuya bir isim ver, ornegin `sanal-portfoy`.
6. **Application and OS Images (AMI)**:
   - **Ubuntu** sec.
   - Altindan **Ubuntu Server 24.04 LTS (HVM), SSD Volume Type** (`64-bit (x86)`) secili olsun.
7. **Instance type**: **`t3.small`** sec (2 vCPU, 2 GiB RAM). `t3.micro` (1 GiB RAM) arayuz derlerken (`npm run build`) bellek yetersizliginden takilabilir.
8. **Key pair (login)**:
   - **Create new key pair** tikla.
   - Isim ver: `sanal-portfoy-key`.
   - Tip: `RSA`, bicim: `.pem`.
   - **Create key pair** dediginde `.pem` dosyasi bilgisayarina inecek. Bu dosyayi kaybetme, bir daha indirilemez.
9. **Network settings** -> **Edit** (veya Create security group) bolumunde su kurallari ayarla:
   - **SSH (TCP 22)**: Source = **My IP** (YALNIZCA kendi IP'n! Herkese acma.)
   - **HTTP (TCP 80)**: Source = **Anywhere (`0.0.0.0/0`)** (Let's Encrypt sertifikasi ve HTTPS yonlendirmesi icin sart.)
   - **HTTPS (TCP 443)**: Source = **Anywhere (`0.0.0.0/0`)**.
   - *(Istege bagli, HTTP/3 icin)* **Custom UDP**, Port = `443`, Source = `0.0.0.0/0`.
   - `5432`, `8000` veya `5173` portlarini KESINLIKLE acma.
10. **Configure storage**: Boyutu `8` yerine **`20` GiB** (`gp3`) yap.
11. Sag alttaki **Launch instance** butonuna bas. Sunucunun durumu `Running` olana kadar 1 dakika bekle.

---

## 2. Sabit IP (Elastic IP) ve `sslip.io` Adresi

Elastic IP baglamazsan sunucuyu kapatip actiginda IP degisir ve HTTPS sertifikasi bozulur.

1. EC2 sol menuden **Network & Security -> Elastic IPs** sayfasina git.
2. **Allocate Elastic IP address** -> alttan **Allocate** tikla.
3. Olusan IP'nin yanindaki kutucugu isaretle -> **Actions -> Associate Elastic IP address**.
4. **Instance** alanindan `sanal-portfoy` sunucunu sec -> **Associate** tikla.
5. Artık sabit IP'n hazir. Ornegin sabit IP'n `3.120.45.6` ise:
   - Noktalari tire (`-`) yap ve sonuna `.sslip.io` ekle.
   - Senin site adresin: **`3-120-45-6.sslip.io`**
   - Ucretsizdir, alan adi satin alman veya DNS ayari yapman gerekmez.

*(Asagidaki komutlarda `3.120.45.6` ve `3-120-45-6.sslip.io` yerine kendi Elastic IP'ni yaz.)*

---

## 3. Sunucuya SSH ile Baglanma

Windows'ta **Git Bash**, macOS/Linux'ta **Terminal** ac.

Once `.pem` anahtarinin iznini kisitla (sadece ilk sefer):

    chmod 400 ~/Downloads/sanal-portfoy-key.pem

Simdi sunucuya baglan:

    ssh -i ~/Downloads/sanal-portfoy-key.pem ubuntu@3.120.45.6

Ilk baglantida `Are you sure you want to continue connecting?` sorusuna `yes` yazip Enter'a bas. Artik `ubuntu@ip-...` satirindasin.

---

## 4. Projeyi Indirme ve Tek Komutla Kurulum

Projeyi klonla ve klasore gir:

    git clone https://github.com/Kkocaoglan/EngineeringDesignProject.git
    cd EngineeringDesignProject

Kurulum betigini kendi `sslip.io` adresinle calistir:

    bash deploy/setup.sh 3-120-45-6.sslip.io

Bu komut sirayla sunlari yapar:

- Docker ve Docker Compose kurulu degilse resmi kurulum betigiyle kurar.
- `.env` dosyasi yoksa `.env.example` uzerinden olusturur; `SECRET_KEY` ve `POSTGRES_PASSWORD` icin rastgele guclu degerler uretip `DATABASE_URL`, `SITE_ADDRESS`, `FRONTEND_ORIGIN` ve `COOKIE_SECURE=true` satirlarini doldurur. (Tekrar calistirirsan mevcut `.env` dosyasini ezmez.)
- Binance erisimini dener; erisilemezse uyari verir.
- Tum konteynerleri derleyip baslatir ve `https://3-120-45-6.sslip.io/api/health` hazir olana kadar bekler.

Ilk kurulum bittikten sonra `docker` komutlarini `sudo` olmadan calistirabilmek icin bir kez `exit` yazip SSH ile tekrar baglan ve proje klasorune gir:

    cd ~/EngineeringDesignProject

---

## 5. Demo Verisi Yukleme (`seed_demo`)

Not: canlida cerez `Secure` oldugu icin `seed_demo`'nun #140 duzeltmesi gerekir; #140 main'e girmeden calistirirsan ilk emirde 401 alirsin.

Ornek demo hesabini ve ornek islemleri yuklemek icin:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.seed_demo

Varsayilan demo girisi: `demo@example.com` / `DemoSifre2026`.

Farkli bir e-posta veya sifre ile yuklemek istersen:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -e DEMO_EMAIL=demo@example.com -e DEMO_PASSWORD=GucluDemoSifre2026 backend python -m app.seed_demo

Komutu tekrar calistirmak yeni islem acmaz. Hesap tutarliligini (mutabakat) dogrulamak icin (`0` tutarsizlik beklenir):

    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.reconcile

---

## 6. Uygulamayi Guncelleme

Yeni kod geldiginde once yedek al, sonra guncelle:

    cd ~/EngineeringDesignProject
    bash ops/backup.sh
    git pull
    docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

**UYARI:** Durdururken veya guncellerken ASLA `docker compose down -v` kullanma! `-v` secenegi veritabanini ve Caddy HTTPS sertifikalarini kalici olarak siler.

---

## 7. Yedek Alma ve Geri Yukleme

PostgreSQL yedegi almak icin:

    cd ~/EngineeringDesignProject
    bash ops/backup.sh

Yedekler `backups/` klasorune `.dump` olarak yazilir ve son 7 yedek otomatik saklanir.

Bir yedekten geri donmen gerekirse, canli port kurallarinin korunmasi icin komutu `COMPOSE_FILE` degiskeniyle calistir:

    COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml bash ops/restore.sh backups/<dosya-adi>.dump

---

## 8. `MARKET_SOURCE=replay` Moduna Gecis

Binance sunucudan engellenirse, internet dalgalanirsa veya demo sirasinda garantili akis istersen kayitli piyasa verisine (`replay`) gecebilirsin:

1. `.env` dosyasini ac:

    nano .env

2. `MARKET_SOURCE=live` satirini bul ve su sekilde degistir:

    MARKET_SOURCE=replay

3. Kaydet ve cik: `Ctrl + O`, `Enter`, `Ctrl + X`.
4. Backend servisini yeniden baslat:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate backend

5. Kontrol et (`"market":"HEALTHY"` gorunmeli, arayuzde **REPLAY** bandi cikar):

    curl -s https://3-120-45-6.sslip.io/api/ready

Canli moda donmek icin `.env` icinde tekrar `MARKET_SOURCE=live` yapip ayni `up -d backend` komutunu calistirman yeterli.

---

## 9. Demo Oncesi Kontrol Listesi

- Tarayicida `https://3-120-45-6.sslip.io` kilit simgesiyle (sertifika uyarisi olmadan) aciliyor.
- Saglik kontrolu `{"status":"ok"}` donuyor:

    curl -s https://3-120-45-6.sslip.io/api/health

- Hazirlik kontrolu `"db":"ok"`, `"market":"HEALTHY"` ve `"symbols_open":12` donuyor:

    curl -s https://3-120-45-6.sslip.io/api/ready

- Arayuzde fiyatlar her saniye kendiliginden guncelleniyor (SSE `/api/stream` aktif).
- `demo@example.com` ile giris yapilabiliyor ve kucuk bir ornek alim-satim emri gerceklesiyor.
- `db` ve `backend` disariya port acmiyor (sadece `frontend` 80/443 acik):

    docker compose -f docker-compose.yml -f docker-compose.prod.yml ps

- Taze yedek alindi (`bash ops/backup.sh`).
- Yedek plan hazir: Binance kesilirse Bolum 8 ile 10 saniyede `replay` moduna gecilebilir.

---

## 10. Sorun Giderme

**Site acilmiyor veya HTTPS sertifikasi alinamiyor**
- AWS Guvenlik Grubunda TCP `80` ve TCP `443` portlarinin `0.0.0.0/0` icin acik oldugunu kontrol et.
- Elastic IP ile `sslip.io` adresindeki sayilarin birebir ayni oldugunu dogrula.
- Caddy loglarina bak:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail=80 frontend

**Giris, kayit veya emirde `403 BAD_ORIGIN` hatasi**
- `.env` icindeki `FRONTEND_ORIGIN=https://3-120-45-6.sslip.io` degeri tarayici adres cubugundaki adresle (sonunda `/` olmadan) birebir ayni olmalidir. Duzelttikten sonra backend'i yeniden baslat:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate backend

**Giris yapiliyor ama sayfa yenilenince oturum dusuyor**
- Siteyi `http://` degil `https://` ile actigindan ve `.env` icinde `COOKIE_SECURE=true` oldugundan emin ol.

**Canli fiyatlar gelmiyor / emirlerde `QUOTE_STALE`**
- Sunucudan Binance erisimini test et:

    curl -fsS https://data-api.binance.vision/api/v3/time

- Yanit gelmiyorsa veya yavassa Bolum 8'deki gibi `MARKET_SOURCE=replay` moduna gec. Backend loglarini gormek icin:

    docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail=80 backend

**`docker` komutu `permission denied` veriyor**
- Kurulumdan sonra yeni grup izni icin SSH'tan `exit` ile cikip tekrar baglan (veya gecici olarak komutun basina `sudo` ekle).

**SSH baglantisi acilmiyor (zaman asimi)**
- Ev/okul internetinin IP'si degismis olabilir. AWS EC2 -> Security Groups -> `22` (SSH) kuralini guncel **My IP** ile yenile.

**Derleme (`--build`) sirasinda sunucu donuyor**
- Sunucu tipinin `t3.small` (2 GiB RAM) oldugunu dogrula; `t3.micro` yetersiz kalir.

**Disk doldu uyarisi**
- Disk durumunu `df -h` ile kontrol et. Eski kullanilmayan Docker imajlarini silmek icin `docker image prune -f` calistir (`docker volume prune` CALISTIRMA, veritabanini siler).

**Yerel bilgisayarda canli yapilandirmayi test etme**
- Kendi bilgisayarinda `.env` dosyasinda `SITE_ADDRESS=localhost`, `FRONTEND_ORIGIN=https://localhost`, `COOKIE_SECURE=true` yapip `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build` calistirabilirsin. Caddy `localhost` icin otomatik yerel sertifika (`tls internal`) uretir; tarayicidaki yerel sertifika uyarisini gecerek `https://localhost` uzerinden deneyebilirsin.

> Not: `.env` degistirdikten sonra `docker compose ... up -d` tek basina yetmez; ortam dosyasi degisikligini gormesi icin `--force-recreate backend` kullan.
