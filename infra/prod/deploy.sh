#!/usr/bin/env bash
# Runs on the server (as "deploy"), called by GitHub Actions after the image is pushed.
#   IMAGE_TAG=<git sha> GHCR_USER=... GHCR_TOKEN=... ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

: "${IMAGE_TAG:?IMAGE_TAG is required}"
[ -f .env ] || { echo "Missing /home/deploy/eink/.env (see infra/prod/.env.example)"; exit 1; }

if [ -n "${GHCR_TOKEN:-}" ]; then
  echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null
fi

export IMAGE_TAG
docker compose pull --quiet
docker compose up -d --remove-orphans
echo "$IMAGE_TAG" > .deployed-tag
docker logout ghcr.io >/dev/null 2>&1 || true

echo "Waiting for the API to report healthy..."
for i in $(seq 1 30); do
  if docker compose exec -T eink-app python -c "import urllib.request,json,sys; sys.exit(0 if json.load(urllib.request.urlopen('http://localhost:8000/api/health', timeout=3))['ok'] else 1)" 2>/dev/null; then
    echo "Healthy: $IMAGE_TAG"
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 3
done
echo "API did not become healthy; recent logs:"
docker compose logs --tail 80 eink-app
exit 1
