# YunoPuck: NHL data pipeline

YunoPuck (formerly PuckIQ and SkateIQ; the repository rename is pending) is a hockey data pipeline. It lands raw NHL play-by-play, loads it into a DuckDB warehouse, models it with dbt, checks its quality, and trains expected-goals (xG) and win-probability models on it, all orchestrated by Airflow. A FastAPI app serves predictions and a small web UI.

Every task, decision and piece of evidence is logged in [`plan.md`](plan.md), and every number below comes from [`metrics.md`](metrics.md), which is generated from the warehouse and model artifacts (`python -m yunopuck.metrics`).

## Results

| | |
|---|---|
| Games in the warehouse | **24,880** (every regular season 2005-06 → 2025-26, except 2020-21, plus 2026-27 to date) |
| Unblocked shot attempts | **1,696,129** |
| Full warehouse rebuild from raw files | **~34 s** (parallel batch load) |
| dbt build on the full history | **33 / 33** models and tests passing in ~1m50s |
| Data-quality checks (latest run) | **6 / 6** passing |
| Automated tests | **254** passing, 0 warnings |

**Expected goals (xG)**, tested on the held-out 2025-26 season (111,099 shots):

| Metric | Model | League-average baseline |
|---|---|---|
| Log loss | **0.218** | 0.249 |
| AUC | **0.766** | 0.5 |
| Total xG vs actual goals | 7,904 vs 7,578 (**+4.3%**) | |

XGBoost (GPU) with a 3-season training window. It was chosen out of 21 candidates (logistic regression and XGBoost configurations × training windows of 3, 5 or all seasons) by season-forward validation on 2022-23 to 2024-25; the test season was never used to choose. Training on all history over-predicted by 11%, because the NHL's shot-type and rebound tagging drifts over time.

**Game win probability**: logistic regression on pre-game Elo, team xG for and against, goal differential, form, rest and back-to-backs, plus tonight's lineup: the projected starting goalie's goals saved above expected and how the projected skaters compare with the team's usual lineup. The pick is made at noon ET, before lineups are posted, so it assumes each team's last starter and skaters repeat; it's updated before puck drop if tonight's NHL roster says otherwise. Team xG comes from an xG model that never saw those shots (out-of-fold scoring).

| Evaluation | YunoPuck | YunoPuck without lineups | Elo alone | App's original formula | Home team always |
|---|---|---|---|---|---|
| Validation, 8 seasons 2016-17 → 2024-25 (season-forward, 10,102 games) | **60.0%** (log loss 0.664) | 59.8% (0.664) | 59.0% (0.668) | 57.7% (0.681) | 54.5% (0.689) |
| Held-out test, 2025-26 (1,312 games) | **53.8%** (0.688) | 53.7% (0.687) | 52.9% | 52.9% (0.699) | 52.2% (0.693) |
| 2026-27 to Dec 2, backtested (446 games, pre-game data only) | **60.1%** (0.664) | 58.7% (0.666) | 57.6% (0.674) | 54.5% (0.704) | 51.6% (0.694) |

The lineup features help on validation and 2026-27 but are a hair worse on 2025-26 log loss; none of the gaps between the two YunoPuck columns is bigger than the noise (a paired bootstrap on log loss gives 95% intervals that include zero). From 2026-12-03 on, every pick is made before the game and scored as made (the live forward test).

For context: betting favorites won 58.6% of NHL games from 2013-14 to 2019-20, a strong published model reached 59.8%, and the estimated ceiling for single NHL games is about 62%, since results are roughly three-quarters luck. The validation average sits in that range. 2025-26 was unusually unpredictable for every method: the lowest home win rate (52.2%), the highest overtime share (24.8%) and tight parity since 2015-16. Elo alone dropped to 52.9% that season, from 55–62% in every other. On 1,312 games, accuracy also carries about ±1.4 points of standard error.

A **live forward test** predicts 2026-27 games before they're played: the first prediction for each game is locked, and it's scored once the game is final.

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

- **Ingest** (`src/yunopuck/nhl.py`, `ingest.py`): typed NHL API client with pydantic validation at the edge, at least 0.5 s between requests, and retry with backoff on transient errors. Only final games are landed, the raw payload is kept unchanged, and backfills are resumable with a journal.
- **Lake** (`lake.py`): `nhl/play_by_play/season=…/game_id=….json`, plus daily snapshots of standings (`nhl/standings/season=…/date=….json`), rosters and club schedules (`nhl/roster|schedule/season=…/team=….json`), and MoneyPuck's validated season files (`moneypuck/shots|teams/season=…/`, stored as downloaded). Re-runs overwrite the same key; writes are atomic. Backed by fsspec, so `s3://` is a URL change (tested against a local S3 mock).
- **Warehouse** (`warehouse.py`): DuckDB reads raw files itself; a load manifest of file fingerprints makes reloads no-ops, and a changed file replaces its rows in one transaction. The whole warehouse rebuilds from the lake with one command, keeping the forward test.
- **dbt** (`dbt/yunopuck`): games and plays unnested from JSON; shot features (rink coordinates normalized to one net, distance, angle, strength state, empty net, rebounds); marts `fct_games`, `fct_team_games`, `fct_shot_attempts` (incremental: a corrected game is replaced whole) and `dim_teams`. Tests include a custom check that play-by-play goals add up to every final score.
- **Data quality** (`quality.py`): freshness, duplicates, games with no plays, schema drift (missing or new JSON keys), and shots missing coordinates. Results go to `marts.dq_results`; failures post to a Discord webhook.
- **Models** (`ml/`): season-forward model selection, GPU XGBoost challengers, leak-free pre-game features (only earlier games), held-out test season, calibration tables, artifacts saved, and metrics in `marts.ml_metrics`.
- **Orchestration** (`dags/`): `yunopuck_daily` (10:00 UTC) runs land → load → dbt build → data quality → score shots → export to the app (grading last night's picks), with one active run, a retry and a failure alert. `yunopuck_picks` makes today's picks at noon ET from each team's projected starter and lineup, and `yunopuck_game_time` updates a pick at 6 pm ET if tonight's NHL roster changes it. `yunopuck_backfill` takes a season parameter.
- **Deployment** (`infra/`, D24/D25, written and checked; not yet launched): one AWS EC2 server, defined in CloudFormation (`infra/aws/server.yml`), runs the whole stack (`infra/docker-compose.prod.yml`: Airflow, DuckDB, Postgres, the app behind Caddy HTTPS) with the raw lake in S3. The server reaches S3 through its IAM role (no access keys) and is administered through Session Manager (no SSH port). Every DAG run ends with a backup of what the lake can't rebuild (live picks, models, the app's picks) to S3, and `python -m yunopuck.ops restore` rebuilds a new machine without overwriting anything.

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

python -m yunopuck.ingest backfill --season 20252026     # land a season of play-by-play (polite: ~0.5 s/request)
python -m yunopuck.warehouse load                        # load DuckDB from the lake
(cd dbt/yunopuck && dbt build --profiles-dir .)          # staging, marts, tests
python -m yunopuck.quality                               # data-quality checks (exit 1 on failure)
python -m yunopuck.ml.xg --select --train 20222023 20232024 20242025 --test 20252026 --device cuda
```

Airflow (WSL/Linux): `bash scripts/airflow_wsl.sh test` runs the daily DAG once; `standalone` starts the UI.

The web app: `python nhl_daily_predictions.py` (http://localhost:8001). It serves the model's predictions exported by the daily pipeline (`python -m yunopuck.ml.forward` via the DAG's forecast + export steps). For Docker, set `JWT_SECRET_KEY` in `.env` first: the compose file runs in production mode and refuses a placeholder key.

## Tests

`pytest`: 254 tests, all offline. Network calls are faked, real API payloads are captured once into `tests_fixtures/`, and dbt runs real builds against throwaway warehouses. Most new behavior was written test-first, and the bug fixes were each confirmed red-green. CI (`.github/workflows/ci.yml`) runs `ruff` and `pytest`.

## Roadmap

Built (evidence in `plan.md`):

- [x] Raw landing with deterministic keys, resumable backfill, atomic writes; daily standings, roster and schedule snapshots
- [x] MoneyPuck shot and team files (2007-08 on) landed with schema validation; their player ids checked against `dim_players`
- [x] DuckDB warehouse: idempotent and rebuildable, loaded in parallel
- [x] dbt staging, shot features, marts, tests (incl. goals vs final score)
- [x] Player identity: `dim_players` keyed by NHL id (4,001 players), trades by team-season, normalized names with an ambiguity flag
- [x] Data-quality checks with a results table and Discord alerting
- [x] Airflow daily and season-backfill DAGs (Airflow 3.4)
- [x] Local Docker Compose stack ([`infra/docker-compose.yml`](infra/docker-compose.yml)): Postgres, RustFS as the S3 lake, Airflow and the app in one command; a full season backfill (1,312 games) runs green inside it
- [x] xG model and win-probability model, selected by season-forward validation, evaluated on a held-out season
- [x] Live forward test for 2026-27
- [x] The web app serves the trained model's predictions with an explanation (GPT-4o removed), with per-client rate limits on its public routes
- [x] [Architecture](docs/architecture.md), [runbook](docs/runbook.md) and a generated [data dictionary](docs/data_dictionary.md) (no undocumented columns, enforced by a test)

Next:

- [ ] Turn on the Discord alert (needs a webhook URL) and record a forced-failure test
- [ ] S3 for the lake: code done and tested end to end against a local S3 mock; needs a real AWS bucket
- [ ] Rebuild the public server (Docker Compose, app + PostgreSQL)

## Project layout

```
src/yunopuck/          pipeline: nhl, ingest, lake, warehouse, quality, pipeline, metrics, ml/
dbt/yunopuck/          dbt project (staging, intermediate, marts, tests, teams seed)
dags/                Airflow DAGs (daily, backfill)
infra/               local Docker Compose stack and the Airflow image
tests/               pipeline, dbt, model and DAG tests
scripts/             backfill progress, Airflow-in-WSL helper
nhl_daily_predictions.py, *.py   the FastAPI app (to move under src/ later)
site_pages.py, templates/, static/   the site: Jinja2 pages, team themes (team_themes.py), CSS/JS
teams.py             team registry shared by the app and the pipeline
GLOSSARY.md, docs/adr/           domain terms and architecture decisions
docs/                architecture, runbook, data dictionary (generated)
plan.md, metrics.md              plan with evidence log; measured numbers
```

## Data sources

- NHL API (`api-web.nhle.com`): public and undocumented. Requests are spaced, cached and retried with backoff.
- [MoneyPuck.com](https://moneypuck.com/data.htm): team analytics in the web app, and the season shot and team files landed in the lake (`python -m yunopuck.moneypuck land`). **Data courtesy of MoneyPuck.com.** Their data is free for non-commercial use with credit; YunoPuck downloads only the files their data page lists, one at a time, a few seconds apart.

## License

MIT. See [LICENSE](LICENSE).
