#!/usr/bin/env bash
# First start of the server stack (D24, D25): build, rebuild the warehouse from the S3 lake, restore the latest backup
# (live picks, models, app picks), score shots, and publish. Safe to re-run: every step is idempotent.
# The DAGs stay paused; unpause them in the Airflow UI only after the cutover (runbook).
set -euo pipefail
cd "$(dirname "$0")/.."
compose() { docker compose -f infra/docker-compose.prod.yml --env-file .env "$@"; }
run() { compose exec -T airflow-scheduler bash -c "cd /opt/puckiq && PYTHONPATH=src:. $*"; }

compose up -d --build
compose ps
echo "Waiting for the scheduler..."
until compose exec -T airflow-scheduler true 2>/dev/null; do sleep 5; done

run python -m puckiq.warehouse rebuild                  # raw tables from every lake file
run python -c "'from puckiq import pipeline; pipeline.dbt_build()'"
run python -m puckiq.ops restore                         # adds live picks, models, app picks; never overwrites
run python -c "'from puckiq import pipeline; print(pipeline.score())'"   # out-of-fold xG with the restored model
run python -c "'from puckiq import pipeline; pipeline.dbt_build(); print(pipeline.export_predictions()); print(pipeline.export_model_summary())'"
domain="$(grep '^PUCKIQ_DOMAIN=' .env | cut -d= -f2)"
echo "Done. Check https://${domain}/model, then follow the cutover steps in docs/runbook.md."
