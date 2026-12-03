# PuckIQ: NHL data pipeline

PuckIQ (formerly SkateIQ; the repository rename is pending) is a hockey data pipeline. It lands raw NHL play-by-play, loads it into a DuckDB warehouse, models it with dbt, checks its quality, and trains expected-goals (xG) and win-probability models on it, all orchestrated by Airflow. A FastAPI app serves predictions and a small web UI.

Every task, decision and piece of evidence is logged in [`plan.md`](plan.md), and every number below comes from [`metrics.md`](metrics.md), which is generated from the warehouse and model artifacts (`python -m puckiq.metrics`).

## Results

| | |
|---|---|
| Games in the warehouse | **24,880** (every regular season 2005-06 → 2025-26, except 2020-21, plus 2026-27 to date) |
| Unblocked shot attempts | **1,696,129** |
| Full warehouse rebuild from raw files | **~34 s** (parallel batch load) |
| dbt build on the full history | **33 / 33** models and tests passing in ~1m50s |
| Data-quality checks (latest run) | **6 / 6** passing |
| Automated tests | **216** passing, 0 warnings |

**Expected goals (xG)**, tested on the held-out 2025-26 season (111,099 shots):

| Metric | Model | League-average baseline |
|---|---|---|
| Log loss | **0.218** | 0.249 |
| AUC | **0.766** | 0.5 |
| Total xG vs actual goals | 7,904 vs 7,578 (**+4.3%**) | |

XGBoost (GPU) with a 3-season training window. It was chosen out of 21 candidates (logistic regression and XGBoost configurations × training windows of 3, 5 or all seasons) by season-forward validation on 2022-23 to 2024-25; the test season was never used to choose. Training on all history over-predicted by 11%, because the NHL's shot-type and rebound tagging drifts over time.

**Game win probability**, tested on 2025-26 (1,312 games):

| Model | Log loss | Accuracy |
|---|---|---|
| **PuckIQ model** (pre-game team xG, form, rest) | **0.685** | **54.6%** |
| Home team wins at the training-set rate | 0.693 | 52.2% (home win rate in 2025-26) |
| The app's original formula (point %, goal diff, last 10) | 0.699 | 52.9% |

NHL games are close to coin flips, so the margins are small. The original formula was worse than just predicting home ice, which is why it's being replaced. A **live forward test** predicts 2026-27 games before they're played: the first prediction for each game is locked, and it's scored once the game is final.

## Architecture

```mermaid
flowchart LR
    NHL["NHL API<br/>play-by-play · scores"] -->|"typed client<br/>retry · rate limit · validation"| LAKE[("Lake<br/>raw JSON, deterministic keys<br/>local folder · S3-ready")]
    LAKE -->|"parallel batch load<br/>manifest = idempotent"| RAW[("DuckDB raw")]
    RAW --> DBT["dbt<br/>staging → shot features → marts<br/>+ tests"]
    DBT --> DQ{"Data-quality checks<br/>→ dq_results · Discord alert"}
    DQ --> XG["xG model<br/>scores every shot"]
    XG --> WP["Win-probability model<br/>→ forward predictions"]
    AF["Airflow (daily + season backfill DAGs)"] -.orchestrates.-> LAKE & RAW & DBT & DQ & XG & WP
```

- **Ingest** (`src/puckiq/nhl.py`, `ingest.py`): typed NHL API client with pydantic validation at the edge, at least 0.5 s between requests, and retry with backoff on transient errors. Only final games are landed, the raw payload is kept unchanged, and backfills are resumable with a journal.
- **Lake** (`lake.py`): `nhl/play_by_play/season=…/game_id=….json`. Re-runs overwrite the same key; writes are atomic. Backed by fsspec, so `s3://` is a URL change.
- **Warehouse** (`warehouse.py`): DuckDB reads raw files itself; a load manifest of file fingerprints makes reloads no-ops, and a changed file replaces its rows in one transaction. The whole warehouse rebuilds from the lake with one command.
- **dbt** (`dbt/puckiq`): games and plays unnested from JSON; shot features (rink coordinates normalized to one net, distance, angle, strength state, empty net, rebounds); marts `fct_games`, `fct_team_games`, `fct_shot_attempts` (incremental: a corrected game is replaced whole) and `dim_teams`. Tests include a custom check that play-by-play goals add up to every final score.
- **Data quality** (`quality.py`): freshness, duplicates, games with no plays, schema drift (missing or new JSON keys), and shots missing coordinates. Results go to `marts.dq_results`; failures post to a Discord webhook.
- **Models** (`ml/`): season-forward model selection, GPU XGBoost challengers, leak-free pre-game features (only earlier games), held-out test season, calibration tables, artifacts saved, and metrics in `marts.ml_metrics`.
- **Orchestration** (`dags/`): `puckiq_daily` runs land → load → dbt build → data quality → score shots → forecast, with one active run, a retry and a failure alert. `puckiq_backfill` takes a season parameter.

### Things the real data taught the pipeline

- Shot coordinates and situation codes only exist from **2009-10**. Earlier seasons are kept for goal-based history, and the models train from 2009-10.
- Historical teams (`PHX` Phoenix Coyotes, `ATL` Atlanta Thrashers) and the Utah rename (Utah Hockey Club → Utah Mammoth) all resolve through one team registry.
- The first full Airflow run failed `dbt build` on these and Airflow retried as designed; the fixes shipped with tests. Other real-data fixes: a timezone bug in the freshness check, DuckDB memory limits, and a race between atomic writes and loads.

## Quick start

Requires Python 3.11+ (the Docker image uses 3.11; tested on 3.13 and 3.12).

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export PYTHONPATH=src:.                                # Windows PowerShell: $env:PYTHONPATH="src;."

python -m puckiq.ingest backfill --season 20252026     # land a season of play-by-play (polite: ~0.5 s/request)
python -m puckiq.warehouse load                        # load DuckDB from the lake
(cd dbt/puckiq && dbt build --profiles-dir .)          # staging, marts, tests
python -m puckiq.quality                               # data-quality checks (exit 1 on failure)
python -m puckiq.ml.xg --select --train 20222023 20232024 20242025 --test 20252026 --device cuda
```

Airflow (WSL/Linux): `bash scripts/airflow_wsl.sh test` runs the daily DAG once; `standalone` starts the UI.

The web app: `python nhl_daily_predictions.py` (http://localhost:8001). It still shows GPT-4o previews until the trained model is wired in (roadmap). For Docker, set `JWT_SECRET_KEY` in `.env` first: the compose file runs in production mode and refuses a placeholder key.

## Tests

`pytest`: 216 tests, all offline. Network calls are faked, real API payloads are captured once into `tests_fixtures/`, and dbt runs real builds against throwaway warehouses. Most new behavior was written test-first, and the bug fixes were each confirmed red-green. CI (`.github/workflows/ci.yml`) runs `ruff` and `pytest`.

## Roadmap

Built (evidence in `plan.md`):

- [x] Raw landing with deterministic keys, resumable backfill, atomic writes
- [x] DuckDB warehouse: idempotent and rebuildable, loaded in parallel
- [x] dbt staging, shot features, marts, tests (incl. goals vs final score)
- [x] Data-quality checks with a results table and Discord alerting
- [x] Airflow daily and season-backfill DAGs (Airflow 3.4)
- [x] xG model and win-probability model, selected by season-forward validation, evaluated on a held-out season
- [x] Live forward test for 2026-27

Next:

- [ ] Point the web app at the trained model's predictions (replaces the GPT-4o percentages)
- [ ] Turn on the Discord alert (needs a webhook URL) and record a forced-failure test
- [ ] S3 for the lake (a config switch; needs an AWS bucket)
- [ ] Player identity across the NHL API and MoneyPuck
- [ ] Data dictionary and runbook
- [ ] Rebuild the public server (Docker Compose, app + PostgreSQL)

## Project layout

```
src/puckiq/          pipeline: nhl, ingest, lake, warehouse, quality, pipeline, metrics, ml/
dbt/puckiq/          dbt project (staging, intermediate, marts, tests, teams seed)
dags/                Airflow DAGs (daily, backfill)
tests/               pipeline, dbt, model and DAG tests
scripts/             backfill progress, Airflow-in-WSL helper
nhl_daily_predictions.py, *.py   the FastAPI app (to move under src/ later)
teams.py             team registry shared by the app and the pipeline
GLOSSARY.md, docs/adr/           domain terms and architecture decisions
plan.md, metrics.md              plan with evidence log; measured numbers
```

## Data sources

- NHL API (`api-web.nhle.com`): public and undocumented. Requests are spaced, cached and retried with backoff.
- [MoneyPuck.com](https://moneypuck.com/data.htm): team analytics in the web app. Data courtesy of MoneyPuck.

## License

MIT. See [LICENSE](LICENSE).
