#!/usr/bin/env bash
# PostgreSQL yedekleme betiği (K3 · görev 3.13 / Kapı 3).
# - Docker Compose `db` servisinden custom (-Fc) formatta pg_dump alır.
# - Yedekler proje kökündeki backups/ klasörüne yazılır (.gitignore'da; repoya girmez).
# - Son 7 yedek saklanır, daha eskileri otomatik temizlenir.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR"

if [[ -f ".env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source ".env"
  set +a
fi

POSTGRES_USER="${POSTGRES_USER:-app}"
POSTGRES_DB="${POSTGRES_DB:-portfolio}"
KEEP_COUNT="${BACKUP_KEEP_COUNT:-7}"
BACKUP_DIR="$ROOT_DIR/backups"

mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%d_%H%M%S)"
BACKUP_FILE="$BACKUP_DIR/${POSTGRES_DB}_${STAMP}.dump"

echo "Yedek alınıyor: $BACKUP_FILE (db=$POSTGRES_DB, user=$POSTGRES_USER)"
if ! docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$BACKUP_FILE"; then
  rm -f "$BACKUP_FILE"
  echo "HATA: pg_dump başarısız oldu." >&2
  exit 1
fi

if [[ ! -s "$BACKUP_FILE" ]]; then
  rm -f "$BACKUP_FILE"
  echo "HATA: Oluşturulan yedek dosyası boş." >&2
  exit 1
fi

# Son KEEP_COUNT (varsayılan 7) yedeği koru, daha eskilerini sil
mapfile -t ALL_BACKUPS < <(ls -1t "$BACKUP_DIR/${POSTGRES_DB}_"*.dump 2>/dev/null || true)
if (( ${#ALL_BACKUPS[@]} > KEEP_COUNT )); then
  for old_file in "${ALL_BACKUPS[@]:KEEP_COUNT}"; do
    rm -f "$old_file"
    echo "Eski yedek silindi: $old_file"
  done
fi

REMAINING="$(ls -1 "$BACKUP_DIR/${POSTGRES_DB}_"*.dump 2>/dev/null | wc -l | tr -d ' ')"
SIZE_BYTES="$(wc -c < "$BACKUP_FILE" | tr -d ' ')"
echo "Yedek tamamlandı: $BACKUP_FILE (${SIZE_BYTES} bayt, saklanan yedek: ${REMAINING}/${KEEP_COUNT})"
