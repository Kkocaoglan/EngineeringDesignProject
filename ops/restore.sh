#!/usr/bin/env bash
# PostgreSQL geri yükleme betiği (K3 · görev 3.13 / Kapı 3).
# Akış: arşiv doğrula -> onay -> backend durdur -> şema sıfırla + pg_restore (--single-transaction)
#       -> backend başlat -> mutabakat (reconcile).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

AUTO_YES=0
RAW_PATH=""
for arg in "$@"; do
  case "$arg" in
    -y|--yes)
      AUTO_YES=1
      ;;
    -*)
      echo "HATA: Bilinmeyen seçenek: $arg" >&2
      echo "Kullanım: bash ops/restore.sh [--yes] <yedek-dosyasi.dump>" >&2
      exit 1
      ;;
    *)
      if [[ -z "$RAW_PATH" ]]; then
        RAW_PATH="$arg"
      else
        echo "HATA: Birden fazla dosya yolu verildi." >&2
        exit 1
      fi
      ;;
  esac
done

if [[ -z "$RAW_PATH" ]]; then
  echo "Kullanım: bash ops/restore.sh [--yes] <yedek-dosyasi.dump>" >&2
  if [[ -d "$ROOT_DIR/backups" ]]; then
    echo "Mevcut yedekler:" >&2
    ls -1t "$ROOT_DIR/backups/"*.dump 2>/dev/null || echo "  (yok)" >&2
  fi
  exit 1
fi

# Göreli yolları cd "$ROOT_DIR" öncesinde mutlak yola çevi
if [[ ! -f "$RAW_PATH" || ! -s "$RAW_PATH" ]]; then
  echo "HATA: Yedek dosyası bulunamadı veya boş: $RAW_PATH" >&2
  exit 1
fi
BACKUP_FILE="$(cd "$(dirname "$RAW_PATH")" && pwd)/$(basename "$RAW_PATH")"

cd "$ROOT_DIR"

read_env_key() {
  local key="$1"
  local file="$2"
  [[ -f "$file" ]] || return 1
  local line
  line="$(grep -E "^[[:space:]]*${key}=" "$file" | tail -n 1 || true)"
  [[ -n "$line" ]] || return 1
  local val="${line#*=}"
  val="${val%$'\r'}"
  val="${val#\"}"
  val="${val%\"}"
  val="${val#\'}"
  val="${val%\'}"
  printf '%s' "$val"
}

POSTGRES_USER="${POSTGRES_USER:-$(read_env_key POSTGRES_USER .env || printf 'app')}"
POSTGRES_DB="${POSTGRES_DB:-$(read_env_key POSTGRES_DB .env || printf 'portfolio')}"

echo "1/5) Veritabanı hazır mı kontrol ediliyor ve yedek arşivi doğrulanıyor..."
docker compose up -d db
DB_READY=0
for _ in $(seq 1 20); do
  if docker compose exec -T db pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
    DB_READY=1
    break
  fi
  sleep 1
done
if (( DB_READY == 0 )); then
  echo "HATA: PostgreSQL 20 saniye içinde hazır olmadı." >&2
  exit 1
fi

if ! docker compose exec -T db pg_restore --list < "$BACKUP_FILE" >/dev/null 2>&1; then
  echo "HATA: Geçersiz veya bozuk pg_dump arşivi, veritabanına dokunulmadı: $BACKUP_FILE" >&2
  exit 1
fi

if (( AUTO_YES == 0 )); then
  echo "UYARI: '$POSTGRES_DB' veritabanındaki mevcut tüm veriler silinip '$BACKUP_FILE' geri yüklenecek."
  read -r -p "Devam etmek için 'evet' yazın: " CONFIRM
  if [[ "$CONFIRM" != "evet" ]]; then
    echo "İşlem iptal edildi."
    exit 1
  fi
fi

echo "2/5) Backend durduruluyor..."
docker compose stop backend

echo "3/5) Şema sıfırlanıyor ve pg_restore (--single-transaction) çalıştırılıyor..."
docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 \
  -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"

docker compose exec -T db pg_restore \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  --single-transaction \
  --no-owner \
  --no-privileges \
  --exit-on-error < "$BACKUP_FILE"

echo "4/5) Backend başlatılıyor..."
docker compose up -d backend

BACKEND_READY=0
for _ in $(seq 1 30); do
  if docker compose exec -T backend python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" \
    >/dev/null 2>&1; then
    BACKEND_READY=1
    break
  fi
  sleep 1
done
if (( BACKEND_READY == 0 )); then
  echo "HATA: Backend 30 saniye içinde /health 200 dönmedi." >&2
  exit 1
fi

echo "5/5) Mutabakat (reconcile) çalıştırılıyor..."
docker compose exec -T backend python -m app.reconcile

echo "Geri yükleme ve mutabakat başarıyla tamamlandı."
