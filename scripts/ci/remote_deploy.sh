#!/usr/bin/env bash
# Runs ON the VM (as root, via `az vm run-command`). Expects: REGISTRY, TAG, DEPLOY_DIR, ACR_NAME in the environment,
# and the compose files already unpacked into $DEPLOY_DIR by the wrapper. Never touches $DEPLOY_DIR/.env except two release lines.
set -euo pipefail
export HOME="${HOME:-/root}"                 # run-command does not always set it; az and docker login need it
cd "$DEPLOY_DIR"
[ -f .env ] || { echo ".env missing in $DEPLOY_DIR: see docs/PIPELINE_SETUP.md, part 4"; exit 1; }
command -v az >/dev/null || { echo "Azure CLI missing on the VM: see docs/PIPELINE_SETUP.md, part 3"; exit 1; }

az login --identity --output none            # the VM's managed identity (AcrPull). No password anywhere.
az acr login --name "$ACR_NAME" --output none

setenv() { grep -q "^$1=" .env && sed -i "s|^$1=.*|$1=$2|" .env || echo "$1=$2" >> .env; }
PREVIOUS=$(grep '^QAFORGE_TAG=' .env | cut -d= -f2 || true)
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.acr.yml --env-file .env)

wait_healthy() {
  for _ in $(seq 1 36); do
    st=$(docker inspect -f '{{.State.Health.Status}}' "$("${COMPOSE[@]}" ps -q api)" 2>/dev/null || echo starting)
    [ "$st" = healthy ] && return 0
    sleep 5
  done
  return 1
}

setenv QAFORGE_REGISTRY "$REGISTRY"
setenv QAFORGE_TAG "$TAG"
"${COMPOSE[@]}" pull
"${COMPOSE[@]}" up -d --no-build --remove-orphans
if wait_healthy; then
  echo "Deployed $TAG (previous: ${PREVIOUS:-none})"
  docker image prune -f >/dev/null
  exit 0
fi
echo "API did not become healthy: rolling back to ${PREVIOUS:-nothing}"
"${COMPOSE[@]}" logs --tail 60 api || true
if [ -n "$PREVIOUS" ]; then
  setenv QAFORGE_TAG "$PREVIOUS"
  "${COMPOSE[@]}" up -d --no-build --remove-orphans
fi
exit 1
