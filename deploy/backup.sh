#!/usr/bin/env bash
# Backs up ServicePilot's database to the backup drive. servicepilot-backup.timer runs it every
# night, or run it by hand:  sudo systemctl start servicepilot-backup
#
# Keeps 30 days of backups. To put one back (this replaces everything in the database):
#   docker exec -i servicepilot-db pg_restore -U servicepilot -d servicepilot --clean --if-exists < FILE.dump
set -euo pipefail

DEST="${SP_BACKUP_DIR:?SP_BACKUP_DIR is not set in /etc/servicepilot.env}"
# The folder lives on the backup drive. If the drive isn't plugged in the folder isn't there,
# and this stops instead of quietly filling up the laptop's own disk
[ -d "$DEST" ] || { echo "$DEST isn't there. Is the backup drive mounted?" >&2; exit 1; }

FILE="$DEST/servicepilot-$(date +%Y-%m-%d-%H%M).dump"
docker exec servicepilot-db pg_dump -U servicepilot -d servicepilot -Fc > "$FILE.partial"
mv "$FILE.partial" "$FILE"

# Even an empty database dumps to a few KB. Anything smaller means pg_dump didn't really work
SIZE=$(stat -c %s "$FILE")
[ "$SIZE" -gt 1000 ] || { echo "Backup looks empty ($SIZE bytes): $FILE" >&2; exit 1; }

find "$DEST" -maxdepth 1 -name 'servicepilot-*.dump' -mtime +30 -delete
echo "Backed up $SIZE bytes to $FILE"
