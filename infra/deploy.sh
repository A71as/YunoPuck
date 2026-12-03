#!/usr/bin/env bash
# Update the droplet to the latest commit of its branch and restart what changed (D24). Run on the droplet,
# by hand or from the deploy workflow. The data volumes (warehouse, models, databases) are never touched.
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --build
docker compose -f infra/docker-compose.prod.yml --env-file .env ps
