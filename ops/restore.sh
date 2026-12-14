#!/usr/bin/env bash
# PostgreSQL geri yükleme betiği (K3 · görev 3.13 / Kapı 3).
# Akış: backend durdur -> public şemasını temizle + pg_restore -> backend başlat -> mutabakat.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR"

if [[ $# -lt 1 ]]; then
  echo "Kullanım: bash ops/restore.sh <yedek-dosyasi.dump>" >&2
  if [[ -d "$ROOT_DIR/backups" ]]; then
    echo "Mevcut yedekler:" >&2
    ls -1t "$ROOT_DIR/backups/"*.dump 2>/dev/null || echo "  (yok)" >&2
  fi
  exit 1
fi

BACKUP_FILE="$1"
if [[ ! -f "$BACKUP_FILE" || ! -s "$BACKUP_FILE" ]]; then
  echo "HATA: Yedek dosyası bulunamadı veya boş: $BACKUP_FILE" >&2
  exit 1
fi

if [[ -f ".env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source ".env"
  set +a
fi

POSTGRES_USER="${POSTGRES_USER:-app}"
POSTGRES_DB="${POSTGRES_DB:-portfolio}"

echo "1/4) Backend durduruluyor..."
docker compose stop backend

echo "2/4) Veritabanı hazırlanıyor ve pg_restore çalıştırılıyor ($BACKUP_FILE)..."
docker compose up -d db
for _ in $(seq 1 20); do
  if docker compose exec -T db pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

# Temiz geri yükleme (append-only trigger çakışması olmaması için şema sıfırlanır)
docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 \
  -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"

docker compose exec -T db pg_restore \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  --no-owner \
  --no-privileges \
  --exit-on-error < "$BACKUP_FILE"

echo "3/4) Backend başlatılıyor..."
docker compose up -d backend

for _ in $(seq 1 30); do
  if docker compose exec -T backend python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" \
    >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo "4/4) Mutabakat (reconcile) çalıştırılıyor..."
docker compose exec -T backend python -m app.reconcile

echo "Geri yükleme ve mutabakat başarıyla tamamlandı."
