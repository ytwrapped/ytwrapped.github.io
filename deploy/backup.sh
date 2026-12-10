#!/usr/bin/env bash
# Ежедневный backup SQLite через безопасный online-backup API.
# Запускать от пользователя recap (cron), не от root.
#
# crontab -u recap -e
# 15 3 * * * /opt/recap/deploy/backup.sh >> /opt/recap/backend/logs/backup.log 2>&1

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/recap/backend}"
DB_PATH="${DB_PATH:-$APP_DIR/data/recap.sqlite3}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
KEEP_DAYS="${KEEP_DAYS:-30}"

cd "$APP_DIR"
mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%d-%H%M%S)"
DEST="$BACKUP_DIR/recap-$STAMP.sqlite3"

"$APP_DIR/.venv/bin/python" -m app.backup "$DB_PATH" "$DEST"
echo "backup: $DEST ($(du -h "$DEST" | cut -f1))"

# Удаляем копии старше KEEP_DAYS дней.
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'recap-*.sqlite3' -mtime +"$KEEP_DAYS" -delete

# Проверяем целостность последней копии.
"$APP_DIR/.venv/bin/python" - "$DEST" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
result = con.execute("PRAGMA integrity_check").fetchone()[0]
con.close()
if result != "ok":
    raise SystemExit(f"integrity_check failed: {result}")
print("integrity: ok")
PY
