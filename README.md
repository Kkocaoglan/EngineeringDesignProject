# Sanal Portföy ve İşlem Simülatörü (CEN317)

Gerçek Binance piyasa verileriyle, sanal bakiye üzerinden kripto alım-satım yapılabilen web simülatörü.

> **Uyarı:** Fiyatlar gerçek, bakiye ve işlemler tamamen sanaldır. Yatırım tavsiyesi değildir.

## Gereksinimler

- **Git** (Windows'ta **Git Bash** ile birlikte gelir)
- **Docker Desktop** (çalışır durumda olmalı)
- **Windows notu:** Tüm komutları PowerShell veya CMD yerine **Git Bash** ile çalıştırın.
- *(İsteğe bağlı — testleri yerel çalıştırmak için: Python 3.12 ve Node.js 22 LTS)*

## Hızlı başlangıç

```bash
git clone https://github.com/Kkocaoglan/EngineeringDesignProject.git
cd EngineeringDesignProject
cp .env.example .env
docker compose up --build
```

Kurulum tamamlandığında adresler:

- **Web arayüzü:** http://localhost:5173
- **API dokümantasyonu:** http://localhost:8000/docs

Önemli notlar:

- **`127.0.0.1` değil, `localhost` ile açın:** Backend oturum çerezleri ve POST isteklerinde `Origin` kontrolü yapar (`FRONTEND_ORIGIN=http://localhost:5173`). `127.0.0.1` farklı kaynak sayıldığı için giriş/kayıt istekleri `403 BAD_ORIGIN` döner.
- **Yalnızca yerel erişim:** `docker-compose.yml` portları güvenlik gereği yalnızca bu bilgisayara (`127.0.0.1`) açıktır. Telefondan veya yerel ağdan denemek gerekirse `127.0.0.1:` önekini yalnızca `frontend` (`5173`) — doğrudan API/`/docs` erişimi gerekirse `backend` (`8000`) — portundan geçici olarak kaldırın; `db` (`5432`) portundan asla kaldırmayın. Arayüz tüm API isteklerini Vite proxy (`/api`) üzerinden backend'e ilettiği için telefondan erişimde ayrıca backend adresi ayarlamak gerekmez; giriş için `.env` içinde `FRONTEND_ORIGIN=http://<bilgisayarın-IP'si>:5173` yapıp backend'i yeniden başlatmanız yeterlidir.
- **`SECRET_KEY`:** En az 32 karakter olmalıdır. `.env.example` içindeki örnek değerle uygulama yerelde açılışta uyarı vererek çalışır; yayın ortamında mutlaka rastgele bir değerle değiştirin.
- Durdurmak için `Ctrl + C` veya `docker compose down` kullanın (`-v` eklemeyin; `docker compose down -v` veritabanı verilerini siler).

## Veri kaynağı modları (`MARKET_SOURCE`)

`.env` içindeki `MARKET_SOURCE` yalnızca şu üç değerden biri olabilir (yanlış bir değer yazılırsa backend açılmaz):

- `live` — Binance canlı fiyatları (varsayılan)
- `replay` — Kayıtlı örnek piyasa verisi (internetsiz çalışma ve demo için)
- `random` — Rastgele simülasyon fiyatları

İnternet yoksa veya Binance'e erişilemiyorsa `.env` dosyasında `MARKET_SOURCE=replay` yapın ve backend'i yeniden başlatın:

```bash
docker compose up -d backend
```

Arayüzde **REPLAY** bandı görünür ve emirler kayıtlı fiyat akışıyla çalışır.

## Demo verisi ve mutabakat

Örnek demo kullanıcısı ve işlemlerini yüklemek için:

```bash
docker compose exec backend python -m app.seed_demo
```

- Varsayılan hesap: `demo@example.com` / `DemoSifre2026`. Değiştirmek için ortam değişkenlerini `-e` ile konteynere geçin:

```bash
docker compose exec -e DEMO_EMAIL=... -e DEMO_PASSWORD=... backend python -m app.seed_demo
```

- Komutu tekrar çalıştırmak yeni işlem açmaz.

Hesap bakiyeleri ile işlem defterinin tutarlılığını doğrulamak (mutabakat) için:

```bash
docker compose exec backend python -m app.reconcile
```

Beklenen sonuç `0` tutarsızlıktır.

## Testler

> **Not:** Aşağıdaki her komut bloğu proje kök dizininden çalıştırılır (aynı terminalde bir sonraki bloğa geçerken önce `cd ..` ile proje köküne dönün).

### Backend

> **Uyarı:** Testler bağlandıkları veritabanındaki tabloları boşaltır; bu yüzden ayrı bir test veritabanı (`portfolio_test`) kullanılır.

```bash
docker compose up -d db
docker compose exec db createdb -U app portfolio_test     # sadece ilk sefer
cd backend
python -m venv .venv          # Windows'ta "python" bulunamazsa: py -3.12 -m venv .venv
source .venv/bin/activate     # Windows Git Bash: source .venv/Scripts/activate
pip install -r requirements.txt -r requirements-dev.txt
export DATABASE_URL=postgresql+asyncpg://app:app_dev_sifre@localhost:5432/portfolio_test
export DB_POOL=null
alembic upgrade head
pytest -q
ruff check .
```

### Frontend

```bash
cd frontend
npm ci
npm run lint
npx tsc -b --noEmit
npm run build
```

### Uçtan uca (E2E)

```bash
cd frontend
npx playwright install chromium   # sadece ilk sefer
npx playwright test
```

Gerçek sunucu akışı, backend `8000` portunda çalışıyorsa koşar.

## Yedek ve geri yükleme

- **Yedek alma:** `bash ops/backup.sh` — `pg_dump -Fc` ile sıkıştırılmış yedek oluşturur ve son 7 yedeği `backups/` altında saklar (`backups/` Git dışındadır).
- **Geri yükleme:** `bash ops/restore.sh backups/portfolio_YYYYMMDD_HHMMSS.dump` — Arşivi `pg_restore` ile doğrular, `backend` servisini durdurup tek işlemde şemayı geri yükler, trafiğe açmadan `python -m app.reconcile` ile mutabakatı denetler ve `/ready` yanıtını kontrol eder.

> **Uyarı:** `docker compose down -v` veritabanını SİLER. Verileri korumak için `-v` kullanmayın; yalnızca `docker compose down` çalıştırın.

## Sık hatalar

| Sorun | Sebep ve çözüm |
|---|---|
| Port dolu (`5432`, `8000` veya `5173`) | Bilgisayarda başka PostgreSQL ya da yerel `uvicorn` / `npm run dev` çalışıyordur. Çakışan servisi kapatın veya `docker-compose.yml`'deki port eşlemesini değiştirin. |
| `127.0.0.1` ile açınca `403 BAD_ORIGIN` | Backend çerez ve `Origin` kontrolü yapar; `127.0.0.1` farklı kaynak sayılır. Siteyi `http://localhost:5173` üzerinden açın. |
| Windows'ta CRLF / `\r` / `bad interpreter` | Komutları **Git Bash** ile çalıştırın. Satır sonları CRLF'e döndüyse (repo `.gitattributes` ile LF'e zorlar) repoyu yeniden klonlayın. |
| `docker compose down -v` sonrası veriler kayboldu | `-v` bayrağı PostgreSQL veri hacmini (`pgdata`) siler. Konteynerleri durdurmak için yalnızca `docker compose down` kullanın. |
| Canlı modda fiyat gelmiyor, emirler `QUOTE_STALE` | Antivirüs HTTPS taraması (ör. Avast Web Shield) Binance bağlantısını kesebilir. Yalnızca `data-api.binance.vision` ve `data-stream.binance.vision` alan adları için istisna ekleyin ya da `.env` içinde `MARKET_SOURCE=replay` ile internetsiz moda geçin. Kontrol: `docker compose exec backend python -c "import urllib.request; print(urllib.request.urlopen('https://data-api.binance.vision/api/v3/ping').status)"` (`200` dönmelidir). |
| Açılışta `SECRET_KEY` uyarısı | `SECRET_KEY` en az 32 karakter olmalıdır. `.env.example`'daki örnek değerle uygulama yerelde çalışır ama uyarı verir; yayında rastgele bir değerle değiştirin. |
| Backend açılmıyor (`MARKET_SOURCE` hatası) | `MARKET_SOURCE` yalnızca `live`, `replay` veya `random` olabilir. `.env` dosyasındaki değeri düzeltin. |

## Proje yapısı ve belgeler

```text
.
├── backend/            # FastAPI, SQLAlchemy, Alembic ve backend testleri
├── frontend/           # React/Vite arayüzü ve Playwright testleri
├── deploy/             # Caddyfile, setup.sh ve terraform/ (AWS canlı yayın altyapısı)
├── ops/                # backup.sh ve restore.sh (PostgreSQL yedekleme/geri yükleme)
├── docs/               # Ekip rehberi, API sözleşmesi, ADR ve kabul kayıtları
├── docker-compose.yml  # PostgreSQL, backend ve frontend servisleri
└── .env.example        # Örnek ortam değişkenleri
```

- **Canlı yayın:** `https://sanalportfoy.duckdns.org` (AWS EC2, Caddy 2 otomatik HTTPS — kurulum: [`deploy/README.md`](deploy/README.md), Terraform: [`deploy/terraform/README.md`](deploy/terraform/README.md))
- Ayrıntılı kurulum, günlük geliştirme akışı ve ekip kuralları: [`docs/ekip-rehberi.md`](docs/ekip-rehberi.md)
- API sözleşmesi: [`docs/api.md`](docs/api.md)
