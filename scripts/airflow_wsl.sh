#!/usr/bin/env bash
# Run the YunoPuck Airflow DAGs inside WSL (Ubuntu) with the data on WSL's own ext4 disk.
#
#   bash scripts/airflow_wsl.sh sync          # copy lake + warehouse from the Windows checkout to ~/puckiq-data
#   bash scripts/airflow_wsl.sh test [date]   # one full run of yunopuck_daily (airflow dags test)
#   bash scripts/airflow_wsl.sh standalone    # Airflow UI + scheduler on http://localhost:8080
#
# One-time setup (already done on this machine): ~/puckiq-venv (Airflow 3.4 + pipeline deps; the folder keeps the
# old name because a venv's paths are absolute),
# ~/dbt-venv (dbt-duckdb), `airflow db migrate`. Reading the lake across /mnt/c is ~20x slower,
# hence the ext4 copy.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$HOME/puckiq-data"     # made before the rename; holds a copy, refreshed by `sync`

export AIRFLOW_HOME="$HOME/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$REPO/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export YUNOPUCK_LAKE_URL="$DATA/lake"
export YUNOPUCK_WAREHOUSE="$DATA/warehouse/yunopuck.duckdb"
export YUNOPUCK_DBT="$HOME/dbt-venv/bin/dbt"
export LOG_FORMAT="${LOG_FORMAT:-text}"

case "${1:-}" in
  sync)
    mkdir -p "$DATA/warehouse"
    rsync -a "$REPO/lake/" "$DATA/lake/"
    cp "$REPO/warehouse/yunopuck.duckdb" "$DATA/warehouse/"
    echo "synced: $(find "$DATA/lake/nhl" -name '*.json' | wc -l) games"
    ;;
  test)
    "$HOME/puckiq-venv/bin/airflow" dags test yunopuck_daily "${2:-$(date -u +%F)}"
    ;;
  standalone)
    "$HOME/puckiq-venv/bin/airflow" standalone
    ;;
  *)
    sed -n '2,10p' "$0"; exit 1
    ;;
esac
