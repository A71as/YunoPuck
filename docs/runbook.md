# YunoPuck runbook

What to do when the pipeline fails, how to backfill, and how to rebuild the warehouse. Every command runs from the repo root with `PYTHONPATH=src:.` set (PowerShell: `$env:PYTHONPATH="src;."`).

## Where things live

| What | Default | Override |
|---|---|---|
| Lake (raw JSON) | `lake/` | `YUNOPUCK_LAKE_URL` (e.g. `s3://bucket/prefix`); `YUNOPUCK_S3_ENDPOINT` for an S3-compatible server (RustFS in the Compose stack) or a mock |
| Warehouse | `warehouse/yunopuck.duckdb` | `YUNOPUCK_WAREHOUSE` |
| DuckDB memory cap | 20 GB on a dev PC, 1500 MB on the server | `YUNOPUCK_DUCKDB_MEMORY` (leave it empty in the server `.env`) |
| dbt executable | `dbt` | `YUNOPUCK_DBT` |
| XGBoost device for scoring | `cpu` | `YUNOPUCK_XGB_DEVICE=cuda` |
| Failure alerts | off | `DISCORD_WEBHOOK_URL` |
| App database | `sqlite:///./skateiq.db` | `DATABASE_URL` |
| `/api/analyze` rate limit per client | 30/min, burst 20 | `ANALYZE_RATE_PER_MINUTE`, `ANALYZE_RATE_BURST` |
| Login/register rate limit per client | 10/min, burst 5 | `AUTH_RATE_PER_MINUTE`, `AUTH_RATE_BURST` |
| Proxies trusted for `X-Forwarded-For` | `127.0.0.1,::1` | `FORWARDED_ALLOW_IPS` (in Docker behind the host's nginx: the bridge gateway, e.g. `172.17.0.1`) |
| "Our Model" page data | the app database's `model_summary` table, written by the DAG's last task (`export_model_summary`); fallback file `model_summary.json` next to the warehouse | `DATABASE_URL`; file: `YUNOPUCK_MODEL_SUMMARY` |
| Developer page `/live-scores-test` | off (404) | `YUNOPUCK_DEV_PAGES=1` |
| Trained models | `ml/artifacts/{xg,winprob}_test_<season>/` | the newest matching folder is used |

Airflow runs in WSL against its own copy of the data, at `~/puckiq-data` (made before the rename). Run `bash scripts/airflow_wsl.sh sync` to refresh that copy from the Windows checkout. It's kept on WSL's disk because reading across `/mnt/c` is about 20× slower.

## Local stack (Docker Compose)

`infra/docker-compose.yml` runs the whole thing in containers: the app's Postgres, RustFS as the S3 lake (MinIO's community images are no longer published), Airflow 3.4 with LocalExecutor and its own Postgres, and the web app. It is separate from the root `docker-compose.yml`, which the old deploy scripts use.

```powershell
python scripts/make_env.py   # creates .env with random local secrets; never prints them or overwrites .env
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
```

| Service | Address (this machine only) | Notes |
|---|---|---|
| Airflow UI | http://localhost:8080 | no login (local only); DAGs start paused |
| Web app | http://localhost:8001 | reads the served tables in the app Postgres |
| RustFS console | http://localhost:9001 | bucket `puckiq-lake`, created by the `lake-bucket` step |
| App Postgres | localhost:5432 | database and user `yunopuck` |

- The repo is mounted read-only at `/opt/yunopuck`, so DAG and pipeline edits apply without a rebuild. The warehouse and dbt's output live in the `yunopuck_data` volume; the trained models are read from the repo's `ml/artifacts/` locally, and from `YUNOPUCK_ARTIFACTS` (the data volume) on the server.
- The stack starts with an empty lake and warehouse. Run the backfill DAG for a season to fill them. To reuse an existing local warehouse, copy it in with `docker compose cp warehouse/yunopuck.duckdb airflow-scheduler:/opt/yunopuck-data/warehouse/` (stop the scheduler first: DuckDB has one writer).
- Rebuild the Airflow image after changing `infra/airflow/requirements-*.txt`. Keep the two `duckdb==` pins equal: the pipeline and dbt open the same file.
- Reset everything: `docker compose -f infra/docker-compose.yml down -v` deletes the volumes, including the warehouse.

## Run it on AWS (D24, D25)

Step-by-step for the parts only you can do (accounts, DNS, cutover): `docs/aws-setup-guide.md`.

One EC2 server in the AWS project (us-east-2) runs `infra/docker-compose.prod.yml`: Airflow, the DuckDB warehouse,
the app's Postgres and the app behind Caddy (HTTPS). The raw lake is an S3 bucket in the same project. Only 80/443 are
public; Postgres and the Airflow UI are on the server's 127.0.0.1, reached through Session Manager (no SSH port):
`aws ssm start-session --target <instance> --document-name AWS-StartPortForwardingSession --parameters
portNumber=8080,localPortNumber=8080`, then http://localhost:8080.

**No access keys.** The server's IAM role (in `infra/aws/server.yml`) may list, read and write `BUCKET/PREFIX/` only:
no delete, no bucket admin, so the lake is append-only. boto, s3fs and DuckDB take its rotating credentials from the
instance metadata service (IMDSv2, hop limit 2 so containers reach it). This machine uses the owner's `aws login`
session, exported into one shell with `aws configure export-credentials --profile puckiq --format powershell`
(those credentials last about 15 minutes, so long copies go through the AWS CLI, which renews the session itself).

**What exists (created by the project owner):** the bucket (versioned, lifecycle rule expiring `PREFIX/backups/`
after 30 days), and a DNS A record for the domain pointing at the stack's Elastic IP.

**From this machine, once (with the exported sign-in in the environment):**
```bash
aws s3 sync lake s3://BUCKET/PREFIX --profile puckiq            # copies the 2.8 GB lake; re-run to resume
YUNOPUCK_LAKE_URL=s3://BUCKET/PREFIX python -m yunopuck.ops backup  # live picks, models, app picks -> S3
```

**The server:**
```bash
aws cloudformation deploy --stack-name puckiq-server --template-file infra/aws/server.yml   --capabilities CAPABILITY_IAM --parameter-overrides LakeBucket=BUCKET --region us-east-2 --profile puckiq
```
At first launch the user data clones the repo to `/opt/yunopuck` and runs `infra/bootstrap-server.sh` (Docker,
firewall, swap, `.env` with random internal secrets and the lake URL; log in `/var/log/yunopuck-bootstrap.log`). Then,
in a Session Manager shell as root:
```bash
cd /opt/yunopuck && nano .env          # YUNOPUCK_DOMAIN (and DISCORD_WEBHOOK_URL)
bash infra/first-boot.sh             # build, rebuild the warehouse from S3, restore, score, publish
```
`first-boot.sh` is safe to re-run. `python -m yunopuck.ops restore` only adds: a pick, model file or app row the server
already has is kept, and files that differ are listed as conflicts instead of being overwritten.

**Cutover (one writer of live picks at a time):**
1. The server's DAGs start paused. Trigger `yunopuck_picks` by hand on the server with the local DAGs still running,
   and compare its picks with the local ones (same model, same data -> same probabilities). Its forward-test rows
   are kept, so trigger it only for games the local pipeline has already picked, or after step 2.
2. Pause all local DAGs (`bash scripts/airflow_wsl.sh` UI) and run `python -m yunopuck.ops backup` locally one last
   time with `YUNOPUCK_LAKE_URL` pointing at S3. On the server, `python -m yunopuck.ops restore` picks up anything new.
3. Unpause `yunopuck_daily`, `yunopuck_picks` and `yunopuck_game_time` on the server. From then on every DAG run ends
   with a backup to S3.

**Updates:** `bash infra/deploy.sh` on the server (`git pull --ff-only`, then rebuild what changed). Data volumes
are never touched. **Rollback:** `git checkout <previous commit> && docker compose -f infra/docker-compose.prod.yml
--env-file .env up -d --build`; if data went wrong, restore an earlier backup with `--stamp`.

## Is today's run healthy?

```sql
-- latest data-quality run (duckdb warehouse/yunopuck.duckdb)
select check_name, status, observed, threshold, detail
from marts.dq_results
where run_id = (select run_id from marts.dq_results order by checked_at desc limit 1);

-- were today's games predicted?
select game_date, count(*) from marts.forward_predictions group by 1 order by 1 desc limit 3;
```

In the Airflow UI (`bash scripts/airflow_wsl.sh standalone`, http://localhost:8080), every task of the last `yunopuck_daily` run should be green.

## When the DAG fails

1. The Discord alert names the DAG, the task, the try number and the error. Each task retries once after 10 minutes before alerting.
2. Find the task in the table below and fix the cause.
3. Re-run it. Every step is idempotent, so you can clear the failed task in the UI (it re-runs that task and everything downstream), or re-run the whole day:
   ```bash
   bash scripts/airflow_wsl.sh test 2026-12-04
   ```

| Failed task | Likely cause | What to do |
|---|---|---|
| `land` | NHL API down, timing out, or rate limiting | Wait and re-run. The client already backs off and retries. Don't lower its request delay. To land one game by hand: `python -m yunopuck.ingest game --season 20262027 --game-id 2026020500`. |
| `land` | Payload no longer validates (the NHL changed its schema) | The error names the field. Update the model in `src/yunopuck/nhl.py` with a captured fixture and a test. Nothing bad was written to the lake, because validation runs before the write. |
| `load_warehouse` | A corrupt or partly written file | Only that batch rolled back, and earlier batches are committed. The log names the batch. Re-land the game with `ingest game … --force`, then re-run. |
| `load_warehouse` | Out of memory or disk | Lower `YUNOPUCK_DUCKDB_MEMORY`, or free disk. The load resumes where it stopped. |
| `dbt_build` | A dbt test failed | Run `cd dbt/yunopuck && dbt build --profiles-dir . --select <model>+` and read which test failed and on which rows (`dbt test --store-failures` keeps them). A new team code needs a row in `seeds/teams.csv` and in `teams.py`. A goals mismatch means the payload is inconsistent, so re-land that game. |
| `dbt_build` | A model's SQL failed on a new payload shape | Reproduce it with a fixture in `tests/test_dbt.py`, fix the model, and re-run. |
| `data_quality` | See the next table | Read `marts.dq_results` for the run. The alert has the same summary. |
| `score_shots` | No trained xG model, or out of memory | With no model the task logs "skipped" and passes. For memory, see `load_warehouse`. |
| `forecast` (`yunopuck_picks`, noon ET) | The schedule endpoint failed, or the win model is missing | Re-run before puck drop. A prediction made after a game starts doesn't count in the forward test, and forecasting keeps only the first prediction per game. |
| `forecast_ahead` (`yunopuck_daily`) | Every day's schedule request failed (NHL API down), or the win model is missing | With no model it logs "skipped" and passes. If every day fails it raises and keeps yesterday's early picks; a single bad day only loses that day's picks. Early picks are provisional and never graded, so a missed run costs nothing: the noon `forecast` still makes the pick that counts. The app database needs migration `0006` (`alembic upgrade head`) before the next export. |
| `repick` (`yunopuck_game_time`, 6 pm ET) | An NHL play-by-play request failed | Re-run before puck drop, or skip it: the early-afternoon pick stands. Updates are shown on the site but never graded; the NHL API can't tell us starting goalies or healthy scratches, only who is on tonight's roster. |
| `export_predictions` | The app database can't be reached | Check `DATABASE_URL` and re-run. Export only adds games not already exported. |
| `land_snapshots` | Some rosters or schedules failed (the error says how many, e.g. "1 of 65") | It's a separate branch, so the game pipeline still ran. `lake/_journal/snapshots_<season>.jsonl` names each failed key and its error. Re-run: snapshots overwrite the same keys. By hand: `python -m yunopuck.ingest snapshots --season 20262027 --date 2026-12-04`. |
| `land_moneypuck` | MoneyPuck is down, or a file fails validation (missing column, wrong season, not a zip) | Separate branch: our NHL pipeline still ran. The error and `lake/_journal/moneypuck.jsonl` say which file and why; nothing was written for it. Wait a day and re-run (`python -m yunopuck.moneypuck land --first 20262027`). If a column was renamed, update `SHOT_COLUMNS`/`TEAM_COLUMNS` in `src/yunopuck/moneypuck.py` with a fixture and a test. An HTML page instead of a zip can mean the download was blocked: don't retry in a loop, and ask MoneyPuck before scraping anything not on their data page. |
| `land_snapshots` | "Standings … are season X, not Y" or "list no teams" | The date falls outside the season (offseason, or the season hasn't started). Nothing was written. Expected in the offseason; pass the right `--season` for a historical date. |

### Web app: users get "Too many requests"

The app limits each client on `/api/analyze` and on login/register and answers 429 with `Retry-After`. If **every** user is limited at once, the app can't see real client addresses: the proxy's address isn't in `FORWARDED_ALLOW_IPS`, so all traffic looks like one client. Set it to the address nginx connects from and restart. If one client is abusive, the limit is doing its job; lower the limits if needed.

### Data-quality checks

| Check | Fails when | What to do |
|---|---|---|
| `raw_freshness` | The newest load is more than 96 h old (warns after 36 h) | `land` or `load_warehouse` has stopped running. Check the scheduler, then those tasks. It's expected in the offseason and over the All-Star break. |
| `duplicate_games` | A `game_id` appears more than once in `raw.play_by_play` | Shouldn't be possible (primary key plus a delete-then-insert per file). Rebuild the warehouse (below) and open a bug. |
| `games_without_plays` | A finished game has an empty `plays` array | The NHL published the game before its events. Re-land it with `ingest game … --force` the next day. |
| `schema_required_keys` | A payload is missing a key the models need | The NHL changed the payload. Update staging and the client model with a test. |
| `schema_new_keys` (warn only) | The payload has a new top-level key | Look at it. If it's useful, add it to staging. If not, add it to the known keys in `quality.py`. |
| `shot_missing_coordinates` | More than 10 % of the latest load's shots have no x/y (warns above 2 %) | Usually a feed problem on one game. The affected shots drop out of xG. Re-land later. |

## Backfill a season

```bash
python -m yunopuck.ingest backfill --season 20232024                 # regular season, resumable
python -m yunopuck.ingest backfill --season 20232024 --game-type 3   # playoffs
python -m yunopuck.ingest history                                    # 2005-06 to 2025-26, skipping 2020-21
python -m yunopuck.warehouse load
(cd dbt/yunopuck && dbt build --profiles-dir .)
python -m yunopuck.quality
```

You can also trigger `yunopuck_backfill` in Airflow with a `season` parameter (8 digits, e.g. `20232024`). It runs land, load, dbt and the checks for that season. A backfill can be stopped and restarted: games already in the lake are skipped, and `--force` re-lands them. On Windows, `powershell -File scripts\backfill_progress.ps1` shows progress.

The current season (2026-27) is the live forward test. It's landed only by the daily DAG and is never used to train or tune models.

## Rebuild the warehouse from the lake

Use this after a corrupted file, a schema change you want applied to all history, or a move to a new machine:

```bash
python -m yunopuck.warehouse rebuild                # ~35 s for 24,880 games on a 16-thread machine
(cd dbt/yunopuck && dbt build --profiles-dir .)     # full rebuild of staging and marts
python -m yunopuck.ml.score --out-of-fold --device cuda   # recompute shot_xg / team_game_xg (or --device cpu)
python -m yunopuck.quality
```

`rebuild` deletes the DuckDB file and reloads every lake file. It **keeps `marts.forward_predictions` and `marts.ml_metrics`**: predictions are made before the games, so they can't be regenerated. Everything else is recomputed. The app's own copy of the predictions (`model_predictions` in the app DB) isn't touched.

Rebuilding from S3: set `YUNOPUCK_LAKE_URL=s3://<bucket>/<prefix>` with AWS credentials from the standard credential chain (environment, `~/.aws`, or an instance role). Never put credentials in the repo.

## Retrain the models

Training seasons run through 2024-25. 2025-26 is the held-out test season, and 2026-27 is the live forward test.

```bash
SEASONS="20092010 20102011 20112012 20122013 20132014 20142015 20152016 20162017 20172018 20182019 20192020 20212022 20222023 20232024 20242025"
python -m yunopuck.ml.xg --select --train $SEASONS --test 20252026 --device cuda
python -m yunopuck.ml.score --out-of-fold --device cuda      # the win model's xG features must be out-of-fold
python -m yunopuck.ml.winprob --select --lineups projected --train $SEASONS --test 20252026   # D22 live model
python -m yunopuck.metrics --tests-passed <n>                # refresh metrics.md
```

`--lineups projected` adds the starting-goalie and lineup features as the early-afternoon pick knows them (each team's last starter and skaters, D21). The saved `metrics.json` records it, and the forecast, game-time re-pick and backtest use the same features. `--select` picks the model type (and the xG training window) by season-forward validation inside the training seasons. The test season is scored once, at the end. A new model folder is used by the daily DAG from the next run on. Predictions already made keep their `model_version`.

## Backtest picks for the analytics pages

Run once, on the machine that holds the warehouse, the trained models and the live forward test:

```bash
python -m yunopuck.ml.backtest          # 2025-26 and 2026-27 up to the first live pick, then export to the app
```

It writes `marts.backtest_predictions` (never `marts.forward_predictions`, so the live record stays live-only), then copies the picks, graded, into the app's `predictions` table. Backtested rows start with "Backtested" in `analysis_text`, and the Predictions and Analytics pages then show a note saying which picks were backtested. It refuses seasons the model trained on, and running it again adds nothing. From then on the daily DAG's `export_predictions` adds each day's live picks to the same table and grades them once the games are final.

## Regenerate the docs

```bash
python -m yunopuck.docs --strict                                   # docs/data_dictionary.md; fails on undocumented columns
(cd dbt/yunopuck && dbt docs generate --profiles-dir . && dbt docs serve --profiles-dir .)   # browsable lineage
```

Column descriptions live only in the dbt YAML (`dbt/yunopuck/models/**/*.yml`, `seeds/seeds.yml`). The slow test `test_every_built_column_is_documented` fails when a model gains a column without a description.

## App database migrations (Alembic)

The app database (`users`, `predictions`, `model_predictions`, `accuracy_stats`, `model_summary`) is versioned with Alembic (`alembic/`, `alembic.ini`). The URL comes from `DATABASE_URL`, the same as the app.

| Situation | Command |
|---|---|
| New, empty database | `alembic upgrade head` |
| Existing database whose tables the app already created (`init_db()` at startup), at the 0001 schema | `alembic stamp 0001`, then `alembic upgrade head` |
| After pulling a commit with a new migration | `alembic upgrade head` |
| Check which revision a database is at | `alembic current` |
| After changing a model in `database.py` | `alembic revision --autogenerate -m "..."`, review the file, commit it. `tests/test_migrations.py` fails until the migration exists. |

The app still runs `init_db()` at startup, which creates any missing tables. Running `alembic upgrade head` in the container at deploy time is a deploy change, so it waits for the T0.9 droplet.
