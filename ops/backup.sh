#!/usr/bin/env bash
# PostgreSQL yedekleme betiği (K3 · görev 3.13 / Kapı 3).
# - Docker Compose `db` servisinden custom (-Fc) formatta pg_dump alır.
# - Yedekler `umask 077` (yalnızca sahip okuyabilir) ile geçici dosyaya yazılıp atomik taşınır.
# - Proje kökündeki backups/ klasörüne yazılır (.gitignore'da; repoya girmez).
# - Son N (varsayılan 7, en az 1) yedek saklanır, daha eskileri otomatik temizlenir.

set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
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
  [[ -n "$val" ]] || return 1
  printf '%s' "$val"
}

POSTGRES_USER="${POSTGRES_USER:-$(read_env_key POSTGRES_USER .env || printf 'app')}"
POSTGRES_DB="${POSTGRES_DB:-$(read_env_key POSTGRES_DB .env || printf 'portfolio')}"
KEEP_COUNT="${BACKUP_KEEP_COUNT:-7}"

if ! [[ "$KEEP_COUNT" =~ ^[0-9]+$ ]] || (( KEEP_COUNT < 1 )); then
  echo "HATA: BACKUP_KEEP_COUNT en az 1 olan pozitif bir tam sayı olmalı (verilen: '$KEEP_COUNT')." >&2
  exit 1
fi

BACKUP_DIR="$ROOT_DIR/backups"
mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%d_%H%M%S)"
BACKUP_FILE="$BACKUP_DIR/${POSTGRES_DB}_${STAMP}.dump"
TMP_FILE="${BACKUP_FILE}.tmp.$$"

cleanup() {
  rm -f "$TMP_FILE"
}
trap cleanup EXIT

echo "Yedek alınıyor: $BACKUP_FILE (db=$POSTGRES_DB, user=$POSTGRES_USER)"
if ! docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$TMP_FILE"; then
  echo "HATA: pg_dump başarısız oldu." >&2
  exit 1
fi

if [[ ! -s "$TMP_FILE" ]]; then
  echo "HATA: Oluşturulan yedek dosyası boş." >&2
  exit 1
fi

mv "$TMP_FILE" "$BACKUP_FILE"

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
