# PuckIQ: pipeline-first rebuild (plan.md)

Goal: turn the SkateIQ prediction app (github.com/A71as/SkateIQ) into **PuckIQ**, a hockey data-engineering project that proves the skills in the New Jersey Devils Data Engineer posting: ingestion, validation, orchestration (Airflow), transformation (dbt), data-quality monitoring with alerts, cloud storage, and data prepared for statistical and ML work, with real documentation.

State lives in this file. A fresh session should be able to continue from it alone.

## Protocol (one task per iteration)

1. Read this file. Pick the first task whose status is `open` and whose dependencies are `done`.
2. Preflight: confirm the repo is cloned, the branch is `puckiq-pipeline`, and the baseline tests pass.
3. Implement only that task. Split it if it is too big for one sitting, and add the pieces below it.
4. Verify by running it (tests, a real run, or a forced failure). Show the real output.
5. Log the result in the Log section: date, task id, what changed, evidence (command and result), numbers for `metrics.md`.
6. Commit locally on the branch with a clear message. Stop.

## User directives (hard rules, never undo)

- The resume may only claim what exists in the repo and is logged in `metrics.md`. No Airflow, dbt, S3 or ML claim before its task is `done` with evidence.
- No secrets in the repo. Only `.env.example` is committed. Credentials are typed by the user, never pasted into chat or logs.
- No push, no GitHub repo rename, and no deploy changes without the user's explicit OK. Local commits on the branch are fine.
- Be polite to public APIs: cache, back off on errors, and keep a request delay. Never hammer the NHL API.
- Every write path is idempotent and re-runnable (upserts, not blind inserts).
- Keep the tests green. Never delete or weaken a test to pass.
- Tell the user honestly about AI assistance. Do not hide it in docs or commit messages.

## Open decisions (grill-me queue)

Resolved answers move to the Decisions section. Ask one at a time.

1. Time budget: how many weeks and hours per week before applying?
2. Cloud target: AWS S3 + RDS, Snowflake trial, or local-only for now?
3. Hockey depth: game-level only, or play-by-play and shots (xG model)?
4. Alerts: Slack webhook, email, or both?
5. Public repo or private until it is finished?
6. Which season(s) to backfill?
7. Keep GPT-4o narratives, or drop them and keep stats only?

## Decisions

(none yet)

## Acceptance criteria (project is done when)

- [ ] One command brings up Postgres, Airflow and the app locally (`docker compose up`).
- [ ] A daily DAG ingests, validates, loads, runs dbt, and runs data-quality checks, and a backfill DAG takes a season parameter.
- [ ] dbt has staging and mart layers with passing tests.
- [ ] Data-quality checks write to a `dq_results` table, and a forced failure triggers an alert.
- [ ] A feature table and a trained, evaluated model exist, with metrics saved (not just claimed).
- [ ] README explains the architecture with a diagram, a data dictionary and a runbook.
- [ ] `metrics.md` holds real numbers (games, rows, checks, runtimes, test counts) and the resume matches it.

## Tasks

Status: `open`, `doing`, `done`, `human` (blocked on the user). Estimates assume one evening each.

### Phase 0: cleanup and baseline

- T0.1 `done` Clone the repo, create branch `puckiq-pipeline`, run the existing tests, record the baseline (37 tests in `test_suite.py`).
- T0.2 `open` (after T0.1) Hygiene: set the local git author name, remove `skateiq.db` from tracking and ignore it, delete dead files, fix README claims that no longer match the code.
- T0.3 `open` (after T0.2) Rename SkateIQ to PuckIQ in code, config (`APP_NAME`), docs and Docker names. Remote repo rename goes to the Human queue.
- T0.4 `open` (after T0.3) Rewrite the README around the pipeline, with a draft mermaid architecture diagram.

### Phase 1: data model and ingestion

- T1.1 `open` Design the schema in layers: raw, staging, marts. Tables for games, teams, players, standings, play-by-play events, MoneyPuck team stats. Add Alembic migrations.
- T1.2 `open` (after T1.1) Ingest schedule and standings from the NHL API into raw, with retry and backoff, idempotent upserts, and fixture-based unit tests.
- T1.3 `open` (after T1.2) Ingest play-by-play for completed games with a resumable journal and a `--season` backfill option.
- T1.4 `open` (after T1.1) Ingest MoneyPuck team CSVs into raw and staging, with schema validation.

### Phase 2: dbt

- T2.1 `open` (after T1.2) Set up a dbt project on Postgres with staging models for each source.
- T2.2 `open` (after T2.1) Build marts: `game_facts`, `team_form`, `shot_events`.
- T2.3 `open` (after T2.2) dbt tests: unique, not_null, relationships, accepted_values, plus a custom test for events per game.

### Phase 3: orchestration and data quality

- T3.1 `open` (after T2.1) Airflow in Docker Compose (LocalExecutor). Daily DAG: extract, validate, load, `dbt run`, `dbt test`.
- T3.2 `open` (after T3.1) Data-quality task: row counts, freshness, duplicates, schema drift, null thresholds. Write results to `dq_results`.
- T3.3 `open` (after T3.2) Alerts on failure or threshold breach. Prove it with a forced failure. (Webhook goes to the Human queue.)
- T3.4 `open` (after T3.1) Parameterized backfill DAG by season.

### Phase 4: statistics and ML

- T4.1 `open` (after T2.2) Build a feature table and train a simple expected-goals model (scikit-learn). Save evaluation metrics (log loss, calibration) as files.
- T4.2 `open` (after T4.1) Write model outputs into the predictions table. Keep GPT-4o text only if the grill-me decision says so.

### Phase 5: cloud and documentation

- T5.1 `open` Land raw files in S3 with boto3, local-first with an S3-compatible fallback. (Credentials go to the Human queue.)
- T5.2 `open` (after T3.3) Data dictionary, runbook, final architecture diagram.
- T5.3 `open` (after all) Fill `metrics.md` with measured numbers only.
- T5.4 `open` (after T5.3) Update the resume bullets from `metrics.md`. Claim only what is `done`.

## Skills to use

- `everything-claude-code:tdd-workflow` for tests-first work on each ingest and DQ task.
- `everything-claude-code:backend-patterns` and `everything-claude-code:security-review` for API handling, retries, and secrets.
- `engineering:testing-strategy` and `engineering:documentation` for T3.2 and T5.2.

## Human queue

- GitHub repo rename (SkateIQ to PuckIQ) and any Digital Ocean or Render changes.
- Slack webhook URL or email credentials for alerts (type them yourself).
- AWS or Snowflake credentials, if chosen.
- Final OK before any push.

## Log

### 2026-12-02 · T0.1 · baseline (done)

- Cloned github.com/A71as/SkateIQ to `C:\Users\Atlas\Coding\SkateIQ` at `main` 97e2b44. Created branch `puckiq-pipeline`.
- Environment: Python 3.13.6, local `.venv` (already gitignored), `pip install -r requirements.txt` (resolved Pydantic 2.x).
- Finding: on `main` the suite did not run. Collection failed with `PydanticUserError: regex is removed. use pattern instead` (`validators.py:160`). The code was written for Pydantic v1, but `requirements.txt` installs v2.
- Fix: `validators.py` swaps `Field(regex=...)` for `Field(pattern=...)` in 5 places, with the same patterns. No test changed. `@validator` (v1 style) still runs on v2 with deprecation warnings; migrating it to `@field_validator` is left for later.
- Evidence: `.venv\Scripts\python.exe -m pytest test_suite.py test_accuracy.py -q -p no:warnings` → `38 passed in 4.89s`.
- Metrics: baseline tests = 38 (37 in `test_suite.py`, 1 in `test_accuracy.py`), all passing after the fix.
