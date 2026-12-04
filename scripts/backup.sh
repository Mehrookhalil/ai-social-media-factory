#!/usr/bin/env bash
# Backs up the database (pg_dump custom format) and the storage folder into ./backups/<timestamp>/.
# Docker install:   scripts/backup.sh docker
# Manual install:   DATABASE_URL=postgresql://... scripts/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
stamp=$(date +%Y%m%d-%H%M%S)
out="backups/$stamp"
mkdir -p "$out"
if [ "${1:-}" = "docker" ]; then
  docker compose exec -T db pg_dump -U factory -d factory -Fc > "$out/factory.dump"
  docker run --rm -v factory_storage:/data:ro -v "$PWD/$out":/out alpine tar czf /out/storage.tgz -C /data .
else
  : "${DATABASE_URL:?set DATABASE_URL}"
  pg_dump "$DATABASE_URL" -Fc > "$out/factory.dump"
  tar czf "$out/storage.tgz" -C storage .
fi
cp -p .env "$out/env.backup" 2>/dev/null || true   # contains the encryption key; keep backups private
echo "Backup written to $out"
