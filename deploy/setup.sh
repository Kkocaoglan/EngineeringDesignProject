#!/usr/bin/env bash
# Ubuntu 24.04 EC2 uzerinde tek komutla canli kurulum betigi.
# Kullanim: bash deploy/setup.sh <SITE_ADDRESS>
# Ornek:    bash deploy/setup.sh 3-120-45-6.sslip.io

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR"

usage() {
  echo "Kullanim: bash deploy/setup.sh <SITE_ADDRESS>" >&2
  echo "Ornek:    bash deploy/setup.sh 3-120-45-6.sslip.io" >&2
}

RAW_ADDRESS="${1:-}"
if [[ -z "$RAW_ADDRESS" || "$RAW_ADDRESS" == "-h" || "$RAW_ADDRESS" == "--help" ]]; then
  usage
  exit 1
fi

SITE_ADDRESS="${RAW_ADDRESS#https://}"
SITE_ADDRESS="${SITE_ADDRESS#http://}"
SITE_ADDRESS="${SITE_ADDRESS%/}"

if [[ -z "$SITE_ADDRESS" || "$SITE_ADDRESS" =~ [[:space:]/] ]]; then
  echo "HATA: Gecersiz SITE_ADDRESS: '$RAW_ADDRESS'" >&2
  usage
  exit 1
fi

SUDO=""
if (( EUID != 0 )); then
  SUDO="sudo"
fi

# 1) Temel araclar (curl, openssl)
if ! command -v curl >/dev/null 2>&1 || ! command -v openssl >/dev/null 2>&1; then
  echo "Gerekli paketler (curl, openssl) kuruluyor..."
  $SUDO apt-get update -y
  $SUDO apt-get install -y curl openssl ca-certificates
fi

# 2) Docker ve Compose plugin (zaten kuruluysa atla)
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  echo "Docker ve Docker Compose eklentisi resmi kurulum betigiyle kuruluyor..."
  curl -fsSL https://get.docker.com | $SUDO sh
  $SUDO systemctl enable --now docker
  if (( EUID != 0 )) && ! id -nG "$USER" | grep -qw docker; then
    $SUDO usermod -aG docker "$USER" || true
    echo "NOT: '$USER' kullanicisi docker grubuna eklendi (bir sonraki SSH oturumunda sudo gerekmez)."
  fi
else
  echo "Docker ve Docker Compose zaten kurulu, kurulum atlandi."
fi

if docker info >/dev/null 2>&1; then
  DOCKER=(docker)
else
  DOCKER=($SUDO docker)
fi

# 3) .env olusturma (varsa ASLA uzerine yazmaz, gizli degerleri ekrana basmaz)
if [[ ! -f .env ]]; then
  if [[ ! -f .env.example ]]; then
    echo "HATA: .env.example bulunamadi." >&2
    exit 1
  fi

  echo ".env olusturuluyor (rastgele SECRET_KEY ve POSTGRES_PASSWORD uretiliyor)..."
  PG_USER="$(grep -E '^[[:space:]]*POSTGRES_USER=' .env.example | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
  PG_DB="$(grep -E '^[[:space:]]*POSTGRES_DB=' .env.example | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
  PG_USER="${PG_USER:-app}"
  PG_DB="${PG_DB:-portfolio}"

  SECRET_KEY="$(openssl rand -hex 32)"
  PG_PASS="$(openssl rand -hex 24)"
  DB_URL="postgresql+asyncpg://${PG_USER}:${PG_PASS}@db:5432/${PG_DB}"

  TMP_ENV="$(mktemp .env.tmp.XXXXXX)"
  chmod 600 "$TMP_ENV"
  trap 'rm -f "$TMP_ENV"' EXIT

  HAS_MARKET_SOURCE=0
  HAS_SITE_ADDRESS=0
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    case "$line" in
      POSTGRES_PASSWORD=*) printf 'POSTGRES_PASSWORD=%s\n' "$PG_PASS" ;;
      DATABASE_URL=*)      printf 'DATABASE_URL=%s\n' "$DB_URL" ;;
      SECRET_KEY=*)        printf 'SECRET_KEY=%s\n' "$SECRET_KEY" ;;
      FRONTEND_ORIGIN=*)   printf 'FRONTEND_ORIGIN=https://%s\n' "$SITE_ADDRESS" ;;
      COOKIE_SECURE=*)     printf 'COOKIE_SECURE=true\n' ;;
      MARKET_SOURCE=*)     HAS_MARKET_SOURCE=1; printf 'MARKET_SOURCE=live\n' ;;
      SITE_ADDRESS=*)      HAS_SITE_ADDRESS=1; printf 'SITE_ADDRESS=%s\n' "$SITE_ADDRESS" ;;
      *)                   printf '%s\n' "$line" ;;
    esac
  done < .env.example > "$TMP_ENV"

  if (( HAS_MARKET_SOURCE == 0 )); then
    printf '\nMARKET_SOURCE=live\n' >> "$TMP_ENV"
  fi
  if (( HAS_SITE_ADDRESS == 0 )); then
    printf '\n# --- Canli ortam (Caddy) ---\nSITE_ADDRESS=%s\n' "$SITE_ADDRESS" >> "$TMP_ENV"
  fi

  mv "$TMP_ENV" .env
  chmod 600 .env
  trap - EXIT
  unset SECRET_KEY PG_PASS DB_URL
  echo ".env olusturuldu (izinler 600, gizli degerler yazdirilmadi)."
else
  echo ".env zaten mevcut, uzerine yazilmadi."
  EXISTING_SITE="$(grep -E '^[[:space:]]*SITE_ADDRESS=' .env | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
  if [[ -n "$EXISTING_SITE" && "$EXISTING_SITE" != "$SITE_ADDRESS" ]]; then
    echo "UYARI: .env icindeki SITE_ADDRESS ($EXISTING_SITE) argumandan ($SITE_ADDRESS) farkli; mevcut .env degeri korunuyor." >&2
    SITE_ADDRESS="$EXISTING_SITE"
  elif [[ -z "$EXISTING_SITE" ]]; then
    echo "UYARI: Mevcut .env icinde SITE_ADDRESS tanimli degil; bu calistirma icin '$SITE_ADDRESS' kullanilacak." >&2
    export SITE_ADDRESS
  fi
fi

# 4) Binance API erisim testi
echo "Binance API erisimi kontrol ediliyor..."
if curl -fsS --max-time 10 https://data-api.binance.vision/api/v3/time >/dev/null 2>&1; then
  echo "Binance API erisilebilir (MARKET_SOURCE=live kullanilabilir)."
else
  echo "UYARI: Binance API'ye (https://data-api.binance.vision/api/v3/time) erisilemedi." >&2
  echo "UYARI: Canli fiyat gelmezse .env dosyasinda MARKET_SOURCE=replay yapip su komutu calistirin:" >&2
  echo "  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate backend" >&2
fi

# 5) Konteynerleri derle ve baslat
echo "Konteynerler derleniyor ve baslatiliyor..."
"${DOCKER[@]}" compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

# 6) /api/health beklemesi (Caddy'nin HTTPS sertifikasini almasi birkac saniye surebilir)
HEALTH_URL="https://${SITE_ADDRESS}/api/health"
CURL_OPTS=(-fsS --max-time 5)
if [[ "$SITE_ADDRESS" == "localhost" || "$SITE_ADDRESS" == *.localhost ]]; then
  CURL_OPTS+=(-k)
fi

echo "Uygulama hazir olana kadar bekleniyor ($HEALTH_URL)..."
HEALTH_OK=0
for _ in $(seq 1 30); do
  if curl "${CURL_OPTS[@]}" "$HEALTH_URL" >/dev/null 2>&1; then
    HEALTH_OK=1
    break
  fi
  sleep 2
done

if (( HEALTH_OK == 1 )); then
  echo "Kurulum basariyla tamamlandi! Adres: https://${SITE_ADDRESS}"
  echo "Demo verisi yuklemek icin:"
  echo "  docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.seed_demo"
else
  echo "HATA: 60 saniye icinde $HEALTH_URL adresinden basarili yanit alinamadi." >&2
  echo "AWS Guvenlik Grubunda 80 ve 443 portlarinin acik oldugunu dogrulayip loglari kontrol edin:" >&2
  echo "  docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail=50 frontend backend" >&2
  exit 1
fi
