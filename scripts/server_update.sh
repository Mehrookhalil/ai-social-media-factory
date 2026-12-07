#!/usr/bin/env bash
# Pull the newest code from GitHub and restart the live server with it. Your data and .env are kept.
#   bash scripts/server_update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
sudo docker image prune -f >/dev/null
echo "Updated. Check https://$(grep '^DOMAIN=' .env | cut -d= -f2)"
