#!/usr/bin/env bash
# Nightly dump of the eink database → local copy (last 7) → R2 (eink/ prefix).
# Cron (as deploy):  30 3 * * * /home/deploy/eink/backup.sh >> /home/deploy/eink/backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p backups

while IFS= read -r line || [ -n "$line" ]; do
  [[ "$line" =~ ^[A-Z_][A-Z0-9_]*= ]] || continue
  key=${line%%=*}; value=${line#*=}
  value=${value%\"}; value=${value#\"}
  export "$key=$value"
done < .env

STAMP=$(date -u +%Y-%m-%dT%H%M%SZ)
FILE="backups/eink-$STAMP.archive.gz"
# The URI carries the password: pass it via stdin, not argv.
printf '%s' "${MONGO_URI/@mongo:/@localhost:}" | docker exec -i negentropix-mongo-1 bash -c 'read -r URI; mongodump --uri "$URI" --db eink --archive --gzip' > "$FILE"
echo "$(date -u) dump ok: $FILE ($(du -h "$FILE" | cut -f1))"
ls -1t backups/eink-*.archive.gz | tail -n +8 | xargs -r rm --

if [ -n "${BACKUP_BUCKET:-}" ] && [ -n "${S3_ACCESS_KEY:-}" ]; then
  docker run --rm -v "$PWD/backups:/backups:ro" \
    -e AWS_ACCESS_KEY_ID="$S3_ACCESS_KEY" -e AWS_SECRET_ACCESS_KEY="$S3_SECRET_KEY" -e AWS_DEFAULT_REGION=auto \
    docker.io/amazon/aws-cli:2.39.5 s3 cp "/backups/$(basename "$FILE")" "s3://$BACKUP_BUCKET/eink/$(basename "$FILE")" \
    --endpoint-url "$S3_ENDPOINT" --only-show-errors
  echo "$(date -u) uploaded to r2://$BACKUP_BUCKET/eink/"
fi
