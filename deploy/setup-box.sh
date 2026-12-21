#!/usr/bin/env bash
# One-time setup on the Linux box for Postgres, settings, and nightly backups.
# Run it from the repo, with the backup folder and the model you picked:
#
#     cd ~/servicepilot
#     bash deploy/setup-box.sh /path/on/backup/drive/servicepilot qwen3.5:0.8b
#
# It's safe to run again. It keeps the same database password, and the database itself
# lives in a Docker volume this never touches.
set -euo pipefail
cd "$(dirname "$0")"

BACKUP_DIR="${1:?Give the backup folder on the external drive, like /media/backup/servicepilot}"
MODEL="${2:-qwen3.5:0.8b}"
[ -d "$BACKUP_DIR" ] || { echo "$BACKUP_DIR isn't there. Make the folder on the backup drive first"; exit 1; }

# docker might need sudo depending on whether you're in the docker group
DOCKER="docker"
docker info >/dev/null 2>&1 || DOCKER="sudo docker"
if $DOCKER compose version >/dev/null 2>&1; then COMPOSE="$DOCKER compose"
elif command -v docker-compose >/dev/null; then COMPOSE="sudo docker-compose"
else echo "Docker Compose isn't installed: sudo apt install docker-compose-plugin"; exit 1; fi

# 1. The database password. Made once, only readable by you, never committed
if [ ! -s db_password.txt ]; then
  (umask 077; openssl rand -hex 24 > db_password.txt)
  echo "Made a new database password in deploy/db_password.txt"
fi
PASSWORD=$(cat db_password.txt)

# 2. Start Postgres and wait until it's ready
$COMPOSE up -d
echo -n "Waiting for Postgres"
for _ in $(seq 30); do
  $DOCKER exec servicepilot-db pg_isready -U servicepilot -d servicepilot >/dev/null 2>&1 && break
  echo -n "."; sleep 2
done
echo
$DOCKER exec servicepilot-db pg_isready -U servicepilot -d servicepilot

# 3. Settings, readable only by root. systemd hands them to ServicePilot when it starts
sudo sh -c "umask 077; cat > /etc/servicepilot.env" <<ENV
SP_DATABASE_URL=postgresql+psycopg://servicepilot:${PASSWORD}@127.0.0.1:5433/servicepilot
SP_SECURE_COOKIES=1
SP_MODEL=${MODEL}
SP_BACKUP_DIR=${BACKUP_DIR}
ENV
echo "Wrote /etc/servicepilot.env"

# 4. The service and the nightly backup
sudo cp servicepilot.service servicepilot-backup.service servicepilot-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now servicepilot-backup.timer
sudo systemctl restart servicepilot
sleep 4
systemctl status servicepilot --no-pager | head -5

# 5. One backup right now, to make sure it works
sudo systemctl start servicepilot-backup
journalctl -u servicepilot-backup -n 3 --no-pager

if [ -f ../backend/data/servicepilot.db ]; then
  echo
  echo "There's an old SQLite database at backend/data/servicepilot.db. To copy it into Postgres:"
  echo "  cd ~/servicepilot/backend && sudo sh -c 'set -a; . /etc/servicepilot.env; set +a; .venv/bin/python -m tools.sqlite_to_postgres data/servicepilot.db'"
fi
echo
echo "Done. Open https://marshallrust.tail6de386.ts.net:8443"
