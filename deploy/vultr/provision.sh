#!/usr/bin/env bash
# Server-side setup for a fresh Vultr Ubuntu 24.04 instance. Run as root from the release directory:
#   cd /opt/dla && bash deploy/vultr/provision.sh
# Idempotent: re-running upgrades the stack in place (new code / weights / .env).
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/dla}"
cd "$APP_DIR"
export DEBIAN_FRONTEND=noninteractive

log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

if ! command -v docker >/dev/null 2>&1; then
  log "Installing Docker Engine + Compose plugin (official repository)"
  apt-get update -q
  apt-get install -y -q ca-certificates curl gnupg
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
fi

log "Firewall: SSH, HTTP, HTTPS only"
apt-get install -y -q ufw >/dev/null
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw allow 443/udp >/dev/null
ufw --force enable >/dev/null

if ! swapon --show | grep -q /swapfile; then
  log "Adding 4 GB swap (model loading headroom)"
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

log "Unattended security upgrades"
apt-get install -y -q unattended-upgrades >/dev/null
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null || true

test -f .env || { echo "Missing $APP_DIR/.env"; exit 1; }
chmod 600 .env
log "Verifying model weights (SHA-256 vs manifest, evaluated mIoU >= 0.75)"
apt-get install -y -q python3 >/dev/null
python3 scripts/verify_weights.py --gate 0.75 --require "$(grep '^DLA_YOLO_WEIGHTS=' .env | cut -d= -f2-)"

log "Building images and starting the stack (first build: ~5-10 min)"
COMPOSE=(docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml)
"${COMPOSE[@]}" build --pull
"${COMPOSE[@]}" up -d --remove-orphans

log "Nightly PostgreSQL backup (03:15, keeps 14 days in /var/backups/dla)"
install -d -m 700 /var/backups/dla
cat > /etc/cron.d/dla-backup <<CRON
15 3 * * * root cd $APP_DIR && bash deploy/backup.sh >> /var/log/dla-backup.log 2>&1
CRON

log "Waiting for the API to become ready"
for i in $(seq 1 90); do
  if "${COMPOSE[@]}" exec -T api curl -fsS http://localhost:8000/api/v1/ready >/dev/null 2>&1; then
    "${COMPOSE[@]}" exec -T api curl -fsS http://localhost:8000/api/v1/ready; echo
    "${COMPOSE[@]}" ps --format 'table {{.Service}}\t{{.Status}}'
    DOMAIN=$(grep '^DLA_DOMAIN=' .env | cut -d= -f2-)
    log "Deployed: https://${DOMAIN}"
    exit 0
  fi
  sleep 5
done
echo "API did not become ready in time; inspect with: ${COMPOSE[*]} logs api worker"
exit 1
