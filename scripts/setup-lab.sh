#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
    echo "ERROR: .env is missing. Create it with the required Compose variables."
    exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: Docker is required."
    exit 1
fi

if command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose -f compose.yaml)
elif docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose -f compose.yaml)
else
    echo "ERROR: Docker Compose is required."
    exit 1
fi

docker info >/dev/null

if ! docker network inspect vault-lab-net >/dev/null 2>&1; then
    docker network create vault-lab-net >/dev/null
fi

echo "Starting PostgreSQL and Vault..."
"${COMPOSE[@]}" up -d

echo "Waiting for PostgreSQL health..."
healthy=false

for attempt in $(seq 1 60); do
    status="$(docker inspect \
        --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
        vault-lab-postgres 2>/dev/null || true)"

    if [[ "$status" == "healthy" ]]; then
        healthy=true
        break
    fi

    sleep 2
done

if [[ "$healthy" != true ]]; then
    echo "ERROR: PostgreSQL did not become healthy."
    docker logs --tail 40 vault-lab-postgres
    exit 1
fi

vault_status="$(docker inspect \
    --format '{{.State.Status}}' vault-learning 2>/dev/null || true)"

if [[ "$vault_status" != "running" ]]; then
    echo "ERROR: Vault container is not running."
    docker logs --tail 40 vault-learning
    exit 1
fi

echo
echo "Docker infrastructure is running."
echo "PostgreSQL: localhost:5434"
echo "Vault:      localhost:8200"
echo
echo "Next steps:"
echo "1. Check Vault status and unseal it if necessary."
echo "2. Start the Nomad agent in a separate terminal."
echo "3. Deploy the Nomad jobs."
