# PuckIQ: pipeline-first rebuild (plan.md)

Goal: refactor the SkateIQ prediction app (github.com/A71as/SkateIQ) into **PuckIQ**, a hockey data-engineering project built on the stack the New Jersey Devils Data Engineer posting names: **Python and SQL ingestion, AWS (S3) landing, a DuckDB warehouse (D14; Snowflake is an optional extra), dbt transformation, Airflow orchestration, data-quality monitoring with alerts, and data prepared for statistical and ML work**, with real documentation.

State lives in this file. A fresh session should be able to continue from it alone.

## Where we are (2026-12-03, handoff to another device)

- Branch `puckiq-pipeline`, pushed to GitHub (not merged; `main` deploys). Clone, then `git checkout puckiq-pipeline`.
- Last check on this machine: `pytest` 254 passed, 1 skipped; `ruff` clean; `dbt build` 49/49.
- 2026-12-03, second device (`C:\Users\lizal\SkateIQ`, Python 3.14.5, fresh `.venv`, no `lake/` or `warehouse/` copied yet): preflight `254 passed, 1 skipped, 1 warning` (the warning is new: Starlette deprecates `httpx` in its TestClient on this machine's newer versions). T0.5 done here: `260 passed, 1 skipped, 1 warning`. `metrics.md` was not regenerated (it needs the warehouse).
- T3.5 done here too: `262 passed, 1 skipped, 1 warning`.
- T1.1 done here: Docker Desktop installed, `.env` made with `scripts/make_env.py`, the Compose stack runs, and the 2025-26 backfill DAG ran in it. Suite `293 passed, 1 skipped, 1 warning`. The stack's lake and warehouse hold only 2025-26; the daily DAG stays paused here (no `model.pkl` files on this machine, and the forward test runs on one machine only).
- 2026-12-03, back on the first device (`C:\Users\Atlas\Coding\SkateIQ`): pulled the second device's 5 commits, preflight `293 passed, 1 skipped`. T2.2 done: `303 passed, 1 skipped`. T2.4 done: `318 passed, 1 skipped`. Site revamp (Friday slice) done: `379 passed, 1 skipped`; front-end skills pass: `399 passed, 1 skipped`.
- Next tasks I can do without the user: the rest of T4.5 (result grading into the DAG first), an ADR for the S3 credential chain, T6.4 (optional).
- Waiting on the user: T4.3 Discord webhook, T1.2 AWS bucket, T0.9 droplet, T5.5 Anthropic key (only if chosen).
- Not in git, so a new device starts without them:
  - `lake/` (2.5 GB raw JSON) and `warehouse/` (DuckDB). Either copy both folders over, or re-land with `python -m puckiq.ingest backfill --season ...` (polite rate: about 3.5 hours for all 21 seasons) and rebuild.
  - **The live forward test (`marts.forward_predictions`) exists only in this machine's `warehouse/`, and it can't be regenerated.** Copy the warehouse file before running the forecast anywhere else, and run the daily forecast on one machine only.
  - `ml/artifacts/*.pkl` (retrain with `python -m puckiq.ml.xg --select ...`), `.env` (copy `.env.example`, fill it in yourself), and `private/` (resumes and the job posting, deliberately never committed; carry them by hand).

## Protocol (one task per iteration)

1. Read this file. Pick the first task whose status is `open` and whose dependencies are `done`.
2. Preflight: confirm the repo is cloned, the branch is `puckiq-pipeline`, and the full suite passes with bare `pytest` (not a single file).
3. Implement only that task. Split it if it is too big for one sitting, and add the pieces below it. For code, go test-first: write the failing test, run it and watch it fail for the expected reason, then write the minimum code to pass. For a bug fix, the failing test reproduces the bug.
4. Verify by running it (tests, a real run, or a forced failure). Show the real output. Run bare `pytest` again, not just the new test, and record the pass and warning counts. For a regression test, prove it red-green: revert the fix, watch the test fail, restore. No "should pass" in the Log, only output.
5. Log the result in the Log section: date, task id, what changed, evidence (command and result), numbers for `metrics.md`.
6. Commit locally on the branch with a clear message. Stop.

## User directives (hard rules, never undo)

- The resume may only claim what exists in the repo and is logged in `metrics.md`. No Airflow, dbt, S3, DuckDB, Snowflake or ML claim before its task is `done` with evidence.
- No secrets in the repo. Only `.env.example` is committed. Credentials are typed by the user, never pasted into chat or logs.
- No push, no GitHub repo rename, and no deploy changes without the user's explicit OK. Local commits on the branch are fine.
- Be polite to public APIs: cache, back off on errors, and keep a request delay. Never hammer the NHL API.
- Every write path is idempotent and re-runnable (upserts / `INSERT OR REPLACE` / dbt incremental `delete+insert`, not blind inserts).
- Keep the tests green. Never delete or weaken a test to pass.
- Never `git push`, and never add `Co-Authored-By` Claude or any similar AI attribution to commit messages (user rule, 2026-12-02; supersedes the earlier "AI assistance in commit messages" line). Commit locally without asking.
- Be honest with the user about what was AI-generated when asked; how to present it publicly is the user's call.

## Target stack

| Layer | Tool | Notes |
|---|---|---|
| Sources | NHL API (`api-web.nhle.com`), MoneyPuck CSVs | Schedule, standings, rosters, boxscores, play-by-play; team and shot data |
| Ingestion | Python (`httpx`, `pydantic`) | Typed clients with retry/backoff, request delay, cache; pydantic models validate payloads at the edge |
| Landing (raw) | AWS S3 | Immutable raw JSON/CSV, partitioned `source/entity/season=/date=/`; RustFS (S3-compatible, D20) in Docker for offline dev |
| Warehouse | DuckDB (D14) | One `warehouse/puckiq.duckdb` file (gitignored) with `raw` → `staging` → `marts` schemas; raw tables loaded straight from S3/RustFS with DuckDB's `httpfs` and `read_json`/`read_csv`; a `raw.load_manifest` table records which files were loaded, so loads are idempotent by file. Single writer: pipeline tasks that write run one at a time |
| Warehouse (optional extra) | Snowflake | Only if time allows near the end: the same dbt project run once against a Snowflake trial via a second dbt target, with run logs and credits kept as evidence |
| Transform | dbt Core (`dbt-duckdb`) | Staging, intermediate, marts; tests, source freshness, docs site |
| Orchestration | Apache Airflow (Docker Compose, LocalExecutor) | Daily DAG, season backfill DAG; dbt rendered as tasks with `astronomer-cosmos` (one dbt thread because of DuckDB's single writer) |
| Data quality | dbt tests + custom checks | Results in `marts.dq_results`; Discord webhook alert on failure or threshold breach (D6) |
| ML | scikit-learn | Expected-goals (xG) model on a feature mart; metrics saved as files and a table |
| App DB | PostgreSQL | Stays as the app's OLTP store (users, auth, served predictions); fed from marts by an Airflow export task |
| App | FastAPI | Reads served tables only; no pipeline logic in the web app |
| CI | GitHub Actions | `ruff`, `pytest`, `sqlfluff`, `dbt parse` (no warehouse credentials in CI) |
| IaC (stretch, D12) | Terraform | S3 bucket and IAM user/policy. Not in the posting |

Why Postgres stays: separating the app's transactional store from the analytics warehouse is a real architecture decision worth explaining in the interview. The web app and its users write to Postgres concurrently, which DuckDB (single writer, embedded) is not built for; the warehouse is rebuilt by the pipeline.

Why DuckDB (D14): the posting names Snowflake only as an "e.g." cloud platform next to AWS. DuckDB is free, runs anywhere, and is columnar and SQL-first like Snowflake, with first-class dbt support; S3 landing covers the AWS line. Interview talking points: same layered dbt project, same idempotent loads, different engine; what would change on Snowflake (`COPY INTO` + storage integration instead of `read_json`, `LATERAL FLATTEN` instead of `unnest`, warehouses and credits instead of a local file).

## Cost and safety conventions (plan conventions, not user directives)

- The warehouse must be rebuildable from S3 + dbt with one command (delete the `.duckdb` file, run the backfill load and `dbt build`).
- S3: one bucket, lifecycle rule on `raw/` dev prefixes, a least-privilege IAM user for the pipeline (read/write on the bucket prefix only). DuckDB reads S3 through a `CREATE SECRET` that uses the AWS credential chain, so no keys go in SQL files.
- Optional Snowflake run: one `XSMALL` warehouse, `AUTO_SUSPEND = 60`, a resource monitor at the trial's credit limit; start the trial only when that task is next (D2).

## Target repo layout

```
puckiq/
├── src/puckiq/
│   ├── clients/        # nhl_api.py, moneypuck.py (from api_utils.py, moneypuck_service.py, caching.py)
│   ├── ingest/         # schedule, standings, rosters, boxscore, play_by_play, results (from game_result_scraper.py, live_scores.py)
│   ├── models/         # pydantic schemas for each payload (from validators.py)
│   ├── land/           # S3 writer (local RustFS / AWS)
│   ├── load/           # S3 → DuckDB raw loader with load manifest + Postgres export
│   ├── quality/        # custom DQ checks, dq_results writer, alerting
│   ├── ml/             # features, train, evaluate, score
│   └── app/            # FastAPI: main.py, routes, auth.py, middleware.py, templates (from nhl_daily_predictions.py, nhl_html.py, analytics_html.py)
├── dags/               # puckiq_daily.py, puckiq_backfill.py
├── dbt/puckiq/         # models/{staging,intermediate,marts}, tests, macros, snapshots
├── infra/              # docker-compose.yml, Airflow image, sql/duckdb_setup.sql, aws/ IAM policy JSON, terraform/ (stretch)
├── warehouse/          # puckiq.duckdb (gitignored)
├── alembic/            # Postgres app-DB migrations
├── tests/              # unit (fixtures), integration, DAG import tests
├── docs/               # architecture.md, data_dictionary.md, runbook.md, adr/ (numbered ADRs)
├── GLOSSARY.md         # domain terms only (game, season, shot attempt, xG, prediction, narrative)
├── metrics.md
└── plan.md
```

The mapping from current files is a starting guess from file names. T0.2 confirms it against the code.

## Open decisions (grill-me queue)

Resolved answers move to the Decisions section. Ask in rounds (the `grilling` skill): each round asks every question whose prerequisites are settled, numbered, each with a recommended answer. Questions that depend on an open one wait for a later round.

Rounds 1–4 are settled (D2–D14).

None open. Add new questions here as they come up.

## Decisions

- D1 (2026-12-02): Target stack is the posting's stack: S3 landing, Snowflake warehouse, dbt, Airflow, with Postgres kept as the app DB. Replaces the old "cloud target" question. Source: user asked to refactor PuckIQ around that stack.
- D2 (2026-12-02, round 1 Q2): No fixed time budget. Work continuously, task by task. Start the Snowflake trial only when the optional Snowflake task (T6.4) is next, so trial days aren't spent on earlier phases.
- D3 (2026-12-02, round 1 Q3): Go down to play-by-play and shots, with an xG model.
- D4 (2026-12-02, round 1 Q5): Repo stays public the whole time. The README must say plainly what is built and what is roadmap.
- D5 (2026-12-02, round 2 Q1): Apply ASAP, Friday 2026-12-04 at the latest. Critical path before applying: T0.2 → T0.3 → T0.7, then resolve the resume's `% VERIFY` lines. Everything else continues after submitting.
- D6 (2026-12-02, round 2 Q4): Alerts stay, because the posting names "monitoring and alert systems". Channel: a Discord webhook (the user's preference) instead of Slack. Proof is a forced failure showing up in Discord.
- D7 (2026-12-02, round 2 Q6a): Win probabilities come from a custom trained game model (T5.3), not an LLM. GPT-4o's regex-parsed percentages and the heuristic fallback get retired.
- D8 (2026-12-02, round 2 Q6b, provisional): OpenAI is out either way (the user no longer pays for it). Narrative text is either dropped or written by Claude Haiku 5.5 from the model's output. Final pick is round 3 Q1.
- D10 (2026-12-02, round 3 Q1): Build the plumbing for both outputs now: the stats/model path and a narrative slot in the schema and DAG. Raw stats and the model ship first; the Claude Haiku 5.5 narratives (T5.5) come later. Supersedes D8.
- D11 (2026-12-02, round 3 Q2): Modern era (2005-06 onward). Train on every complete season, skipping 2020-21; test on 2024-25; run live on 2025-26. Open sub-questions in round 4: whether 2012-13 (48-game lockout season) and 2019-20 (cut short by COVID) count as complete, and the first season with reliable shot locations for the xG model (T2.3 checks this against the data; the game model can still use 2005-06 onward).
- D12 (2026-12-02, round 4 Q2): The posting does not mention Terraform or infrastructure as code (checked against the full text, saved in `private/job_posting.md`). Infrastructure setup stays a SQL script plus console steps (T1.4); Terraform is a stretch only.
- D13 (2026-12-02, round 4 Q1): 2012-13 (48-game lockout) and 2019-20 (stopped early) stay in training; the game model gets a games-played-so-far feature. The xG model starts at the first season with reliable shot locations, found from the data in T2.3.
- D14 (2026-12-02, round 4 Q2): Warehouse is DuckDB reading raw files from S3, from now on. Supersedes D1's Snowflake warehouse: the posting lists Snowflake only as an "e.g." cloud platform. One real Snowflake run (T6.4) is an optional extra, and the resume claims Snowflake only if T6.4 is `done`.
- D15 (2026-12-02, round 5): Wire the already-tested retry client and structured logging into the running app instead of dropping those resume claims (T0.2e).
- D19 (2026-12-03, from validation data): The xG model's training window is a hyperparameter chosen by season-forward validation, alongside the model type. On folds 2022-23…2024-25 a 3-season window beat 5 seasons and all history for every model type, because NHL event tagging drifts (rebounds, shot types). Selected: XGBoost depth 3, last 3 training seasons. The win model keeps all seasons from 2009-10 (logistic won its selection).
- D18 (2026-12-03, from the data, per D13): Shot coordinates and situation codes exist from 2009-10 on. In a 10 % sample, 2005-06 to 2008-09 are missing x/y on 99.6–99.7 % of unblocked attempts and situationCode on ~98–99 %, and record about 30 % fewer attempts per game; from 2009-10 missing x/y is ≤ 0.1 %. So the xG model and the win model (whose features include team xG) train on 2009-10 through 2024-25 minus 2020-21; test 2025-26 and the live 2026-27 forward test stay as in D17. 2005-06 to 2008-09 stay in the warehouse for goals-based history.
- D17 (2026-12-02, user confirmed): Model seasons. Train on 2005-06 through 2024-25 (minus 2020-21; 2012-13 and 2019-20 included per D13), held-out test season 2025-26, and 2026-27 as a live forward test scored as games finish. 2026-27 is never used for training and isn't part of the history backfill; the daily DAG lands it. The xG model starts at the first season with reliable shot locations (D13), checked once the backfill is done. Replaces the split in D11.
- D16 (2026-12-02, Claude's call after the user said "do as much of the roadmap as we can"; user may override): (a) new pipeline code lives in a new `src/puckiq/` package, and the existing app files stay at the root until T4.5 points the app at served tables (T0.4 is narrowed to the pipeline package, so the working app doesn't churn before applying); (b) no Docker on this machine, so landing writes to a local `lake/` folder with the exact S3 key layout behind an fsspec URL, and S3/MinIO is a config switch once Docker or AWS credentials exist (T1.2); (c) Airflow runs in WSL Ubuntu (`airflow standalone`) instead of Docker Compose (T1.1, T4.1).
- D20 (2026-12-03, user chose RustFS on Claude's recommendation): The local S3-compatible lake in Docker is RustFS (`rustfs/rustfs:1.0.7`, Apache-2.0), not MinIO. MinIO's `minio/minio` and `minio/mc` images are gone from Docker Hub (API: "object not found"), and Quay returns 401 without a login. Chainguard's MinIO offers only an unpinnable `latest` tag and has no shell for health checks. The pipeline only depends on the S3 API through `PUCKIQ_S3_ENDPOINT`, so the server can be swapped without touching the code.
- D21 (2026-12-03, user): The win model accounts for nightly lineup deviations (injuries, scratches, starting goalies) and is trained on them. Source: NHL API only (each game's posted lineup and daily roster snapshots; no lineup sites, no paid feed). Picks are made in the early afternoon; a pick is updated only if a game-time decision changes the lineup (e.g., a different starting goalie).
- D22 (2026-12-03, user): Build the lineup-aware model now, but publish it (model, site, metrics.md, resume numbers) only if it beats the current model on both validation and the 2025-26 held-out test.
- D23 (2026-12-03, user): "Make the projected lineup model the live model". The user accepted it despite D22: it's better on validation and 2026-27, but 0.0004 worse on 2025-26 log loss, and all gaps are within noise. Live picks are made at noon ET from projected lineups. A game-time re-pick at 6 pm ET is shown on the site but never graded.
- D24 (2026-12-03, user): "Let's assume the 1 droplet plan, continue with development". Everything moves off the local machine. One Digital Ocean droplet runs the whole compose stack (Airflow, DuckDB warehouse, Postgres app DB, app behind HTTPS), and the raw lake is in AWS S3. Supersedes D9 ("Airflow runs locally, not on the droplet"). The user creates the accounts and resources and types the secrets on the server. Only one machine writes live picks at a time: cut over only after a day of matching runs.
- D25 (2026-12-03, user): "Yes, switch to EC2". The server is one AWS EC2 instance in the user's AWS project (us-east-2), not a Digital Ocean droplet, defined in CloudFormation (`infra/aws/server.yml`). The lake reaches S3 through the instance's IAM role, so there is no long-lived access key anywhere; this PC uses the user's `aws login` sign-in. Shell and Airflow UI go through Session Manager, so no SSH port is open. Default size c7i-flex.large (the 4 GB type the free plan allows), t3.medium after the paid upgrade. Supersedes D24's droplet; the rest of D24 (one server, lake in S3, one writer of live picks, cutover) stands.
- D26 (2026-12-03, user): "swap the name of our project to YunoPuck". PuckIQ is also the name of an unrelated, active hockey analytics site (puckiq.com). User chose "Everything in the repo": display name, Python package (`yunopuck`), DAG ids, dbt project, env vars (`YUNOPUCK_*`), Docker names. Kept, as outside identifiers: AWS resources made under the old name (bucket, the `puckiq-server` stack, the `puckiq` CLI profile), the git branch `puckiq-pipeline`, the WSL folders `~/puckiq-venv` and `~/puckiq-data`, and the GitHub repo URL until the user renames it to YunoPuck. Domain: yunopuck.com (bought by the user).
- D27 (2026-12-04, user): "the hiring? section feels too pushy ... i want the site to show off first load is our accuracy overall, and can break down our accuracy per season". Nav is Tonight · Record · How it works (`/model` and `/analytics` 301 to the new pages). Tonight opens on the record, rendered by the server: headline = this season so far (2026-27: 60.5%, 270 of 446) next to picking the home team, then each other season (2025-26: 54.4%, graded picks) and all seasons. Only the graded seasons, no older ones. The Hiring/Engineer pitch is gone. The 53.8% held-out test of 2025-26 is explained on How it works, not marketed. Picks show on every card from one read-only `/api/picks/{date}`.
- D28 (2026-12-04, user): "the your team views are too monochrome for each team, and should be more uniquely color blocked for each team ... (stars, wild), (devils, hurricanes)" and "the monochromatic is also hard to distinguish". A team is now several of its own colors in fixed places, like a jersey: a nav band, two hem stripes, the page ground and the accent (`team_themes.TEAM_LOOKS`), all from the club's palette (`TEAM_PALETTES`). Clubs that share colors are told apart by which color goes where; `look_distance` (OKLab) keeps every pair at least 0.15 apart and the named pairs at least 0.25.
- D9 (2026-12-02, round 2 Q7): Nobody knows what happened to the old droplet. Build a new Digital Ocean droplet from scratch with `docker-compose.prod.yml` (app + Postgres) after T0.3. Retire Render (`render.yaml`). Airflow runs locally, not on the droplet.

## Acceptance criteria (project is done when)

- [x] One command brings up Postgres, RustFS (S3), Airflow and the app locally (`docker compose -f infra/docker-compose.yml --env-file .env up`).
- [ ] A daily DAG lands raw data in S3, loads DuckDB `raw` from S3 (idempotent by file), runs `dbt build`, runs DQ checks, exports served tables to Postgres; a backfill DAG takes a season parameter.
- [ ] dbt has staging, intermediate and mart layers on DuckDB with passing tests, source freshness, and a generated docs site.
- [ ] DQ results land in `DQ_RESULTS`, and a forced failure triggers an alert (screenshot or log in the Log).
- [ ] A feature mart and a trained, evaluated xG model exist, with metrics saved (not just claimed).
- [ ] The whole warehouse rebuilds from S3 + dbt with one command.
- [ ] README explains the architecture with a diagram, plus a data dictionary and a runbook.
- [ ] CI is green (lint, tests, `dbt parse`).
- [ ] `metrics.md` holds real numbers (games, rows, checks, runtimes, test counts, and Snowflake credits used if T6.4 ran) and the resume matches it.
- [ ] `GLOSSARY.md` defines the domain terms, and ADRs exist for the hard-to-reverse choices (warehouse vs app DB, DuckDB instead of Snowflake, S3 access through the credential chain instead of keys).

A box is ticked only when a Log entry shows the evidence (command and output) for it. Re-read this list line by line before calling the project done.

## Tasks

Status: `open`, `doing`, `done`, `human` (blocked on the user). Estimates assume one evening each.

### Phase 0: cleanup, audit and baseline

- T0.1 `done` Clone the repo, create branch `puckiq-pipeline`, run the existing tests, record the baseline (37 tests in `test_suite.py`; also check `test_accuracy.py`).
- T0.2 `done` (after T0.1) Audit current state and log it: which storage is live (README says JSON, repo has `skateiq.db` and `database.py`, resume says PostgreSQL via SQLAlchemy), which deploy target is live (`render.yaml` vs Digital Ocean scripts), what each module does. Flag any resume claim the code does not support. Facts already found in the plan audit (2026-12-02), to confirm and extend: `database.py` falls back to `sqlite:///./skateiq.db` when `DATABASE_URL` is unset; `docker-compose.prod.yml` runs `postgres:15-alpine` and sets `DATABASE_URL` for the app (supports the Postgres claim if that is what runs on the droplet); `render.yaml` declares no database; `.github/workflows/deploy.yml` deploys to Digital Ocean on every push to `main`; `data/predictions.json` is still committed; the win probabilities are not a model: `nhl_daily_predictions.py` asks GPT-4o (hard-coded `model="gpt-4o"`, line 575) for a preview, then regex-parses "Home Team: XX%" out of the text, falling back to a points/goal-diff/last-10 heuristic when parsing fails; `alembic` is in `requirements.txt` but there is no `alembic/` folder; there is no LICENSE file.
- T0.2a `done` (after T0.2) Test honesty, test-first: `test_accuracy.py` catches every exception and returns True/False, so it can never fail (pytest warns "return instead of assert"), and it runs on the real `skateiq.db`. Make it assert on real behavior against a temp SQLite DB fixture. Prove it can fail: break `update_accuracy_stats` locally, watch it go red, restore. This strengthens a test; it does not weaken one.
- T0.2c `done` (after T0.2; before applying, per D5) Real standings, test-first: `moneypuck_service.get_team_stats` invents wins, losses, OTL, points, point %, streak, last-10 and home/road records from goal differential (`moneypuck_service.py:181-232`), and those numbers feed the preview prompt and the fallback heuristic. Take real records from the NHL API standings endpoint (cached, polite), keep MoneyPuck for the xG/Corsi/Fenwick/PP/PK numbers, and delete the estimates. A test proves a known team's record matches a recorded standings fixture.
- T0.2f `done` (after T0.2c; before applying, per D5) Real rosters, test-first: `MoneyPuckService.get_team_roster` returns placeholders ("New Jersey Devils Forward 1", "... Goalie 1") for every team (`moneypuck_service.py`, `get_team_roster`). Because that result is never empty, the NHL `/roster/{team}/current` fallback in `NHLDataFetcher.get_team_roster_summary` never runs, so the preview prompt is told placeholder names are real players. Make the NHL roster endpoint the source (cached, through `fetch_json`), remove the placeholders, and say "unavailable" when it fails. (Utah name check split out to T0.2g.)
- T0.2g `done` (after T0.2f; grew into end-to-end reconciliation, see Log) Team names: standings now say "Utah Mammoth", but `nhl_daily_predictions.py` maps "Mammoth" to "Utah Hockey Club" and `moneypuck_service.team_mapping` only knows "Utah Hockey Club". Test-first: a game listed as "Utah Mammoth" resolves to `UTA` for stats, standings and roster.
- T0.2d `done` (after T0.2) Secure write endpoints, test-first: `POST /api/update-result` takes a raw `dict` with no authentication, so anyone can rewrite game results and the accuracy stats; `POST /api/predictions/lock` also has no auth; `POST /api/admin/scrape-results` accepts any logged-in user ("add admin role check" TODO). Require auth plus an admin flag on writes, validate bodies with pydantic models. Tests show 401/403 for anonymous and non-admin callers.
- T0.2e `done` (D15) Make the resume's "retry with backoff" and "structured logging" claims true in the running app by wiring in the already-tested `api_utils` (retry/backoff) and `logging_config` (JSON logs), or drop those claims. Today only the test suite imports `api_utils`, `caching`, `validators`, `exceptions`; the app imports none of them, and `config`, `logging_config` and `middleware` are imported by nothing.
- T0.2h `done` (after T0.2d) Fix `/api/live-scores` and `/api/live-scores/refresh`: both call `live_score_service.get_live_scores()` without the required `date` argument, so they always return 500 (found in T0.2d). Test-first; default to today.
- T0.2i `done` (2026-12-03; per-client token buckets on `/api/analyze` and login/register, `middleware.py`) `/api/analyze` is public and every uncached call costs an LLM request. Add per-client rate limiting, or require login, before the new droplet goes live (T0.9). `middleware.py` already has an unused `RateLimitMiddleware` (token bucket) to start from.
- T0.2b `done` (after T0.2a) Pydantic v2 and warnings: move `@validator` → `@field_validator` and `class Config` → `model_config` in `validators.py` and `config.py`, `declarative_base` import → `sqlalchemy.orm`, set `asyncio_default_fixture_loop_scope`, replace `datetime.utcnow()` in `database.py` (column defaults and `update_accuracy_stats`, surfaced in T0.2g) and `auth.py` (token expiry, surfaced in T0.2d), replace FastAPI `@app.on_event("startup"/"shutdown")` with a lifespan handler (surfaced once tests imported the app in T0.2e). Goal: bare `pytest` reports 0 warnings (T0.1 baseline: 9; after T0.2e: 17; after T0.2g: 47; after T0.2d: 183, almost all `utcnow()` from auth and user creation).
- T0.3 `done` (after T0.2; README endpoint fixes moved into T0.7, which rewrites the README) Hygiene: set the local git author name, untrack and ignore `skateiq.db`, consolidate `CODE_AUDIT_REPORT.md`, `FEATURES.md`, `IMPLEMENTATION_GUIDE.md`, `DOCKER_QUICKSTART.md`, `DEPLOYMENT.md` into `docs/`, remove dead files, add the missing LICENSE file the README refers to, fix README endpoint inconsistencies.
- T0.4 `done` (narrowed by D16: pipeline package + pyproject now; moving the existing app files waits for T4.5) Restructure into the `src/puckiq/` layout with `pyproject.toml`; move code without changing behavior; tests stay green.
- T0.5 `done` (2026-12-03; code, config, local Compose and current docs; deploy files and identifiers tied to outside systems or existing data keep the old name, see Log) (after T0.4) Rename SkateIQ to PuckIQ in code, config (`APP_NAME`), docs and Docker names. Remote repo rename goes to the Human queue.
- T0.6 `done` (workflow written and checked locally; first real run happens when the user pushes) CI: GitHub Actions running `ruff` and `pytest` on every push to the branch. Add a new workflow file; never edit `deploy.yml`, which deploys to Digital Ocean on any push to `main` (so merging this branch into `main` is a deploy and goes to the Human queue).
- T0.7 `done` (after T0.3; **jumps the queue per D5: do T0.2 → T0.3 → T0.7 before anything else**) Pre-apply README: describe what PuckIQ does today (ingest, validate, reconcile, test), with a simple diagram, plus a Roadmap section (S3, DuckDB, dbt, Airflow, Discord DQ alerts, xG, trained win-probability model replacing the GPT-4o percentages). Say plainly that today's percentages are GPT-generated and are being replaced (D7). Claims only what T0.2 confirmed.
- T0.9 `human` (after T0.3, per D9) Create a new Digital Ocean droplet (the user does the signup and billing), add the deploy secrets to GitHub, and deploy `docker-compose.prod.yml`. Delete `render.yaml` in the same change. Needs the user's OK before any push to `main`.
- T0.8 `done` (after T0.2) Domain model: start `GLOSSARY.md` with the terms the pipeline joins on and the hiring manager will probe: game (NHL `gameId` vs MoneyPuck game id), season (`20232024` format), team (renames and relocations), player identity, shot attempt (unblocked: goal, shot on goal, miss), xG, prediction vs narrative. No implementation details in it. Write `docs/adr/0001-warehouse-vs-app-db.md` for D1.

### Phase 1: infrastructure

- T1.1 `done` (2026-12-03: stack up and healthy under Docker Desktop; 2025-26 backfill DAG ran green inside it, see Log) (after T0.5) Docker Compose: Postgres, RustFS (was MinIO, D20), Airflow (webserver, scheduler, metadata DB), app. `.env.example` lists every variable.
- T1.2 `human` AWS: create the S3 bucket and IAM user/role (or approve Terraform in T1.4). User types credentials.
- T1.4 `done` (DDL lives in `src/puckiq/warehouse.py`; the DuckDB S3 secret is `warehouse.configure_s3`, tested against a moto S3 mock 2026-12-03; IAM policy waits for T1.2) `infra/sql/duckdb_setup.sql`: `raw`/`staging`/`marts` schemas, `raw.load_manifest`, `httpfs` and a `CREATE SECRET` using the AWS credential chain (MinIO endpoint for local dev). Least-privilege IAM policy JSON in `infra/aws/`. Record why in `docs/adr/0002-duckdb-instead-of-snowflake.md` and `docs/adr/0003-s3-credential-chain-not-keys.md`.

### Phase 2: ingestion and landing

- T2.1 `done` (after T0.4) Typed NHL API client: retry with backoff, request delay, cache, pydantic models; fixture-based unit tests.
- T2.2 `done` (2026-12-03) Land schedule, standings and rosters as raw JSON in S3/RustFS with deterministic keys (re-runs overwrite the same object).
- T2.3 `done` (play-by-play; boxscores skipped because play-by-play already carries final scores and teams) Land boxscores and play-by-play for completed games with a resumable journal and a `--season` backfill option.
- T2.4 `done` (2026-12-03) Land MoneyPuck team and shot CSVs with schema validation. Then check MoneyPuck's player ids against `dim_players` (moved here from T3.2: nothing to match until MoneyPuck data is landed).
- T2.5 `done` (local lake; S3 is a URL switch) Load S3 into DuckDB `raw` tables (`read_json` / `read_csv` over `s3://` paths), idempotent by file through `raw.load_manifest` (file key, ETag, rows, loaded_at); a changed ETag reloads that file. Prove it: run the load twice and log identical row counts.

### Phase 3: dbt on DuckDB

- T3.1 `done` (after T2.5) dbt project with `dbt-duckdb`; sources with freshness; staging models unnesting JSON (`unnest`, `json_extract`) for each source. Keep Snowflake-specific SQL out of models, or behind macros, so T6.4 stays possible.
- T3.2 `done` (2026-12-03; NHL-side identity: `dim_players`, `fct_player_team_seasons`, `normalize_name`; the MoneyPuck id check moved to T2.4) Intermediate models: player identity resolution (name normalization, IDs across NHL API and MoneyPuck), team renames/relocations.
- T3.3 `done` (`fct_games`, `fct_team_games`, `fct_shot_attempts`, `dim_teams`; `dim_players` and `fct_player_team_seasons` added with T3.2) Marts: `fct_games`, `fct_shot_events`, `dim_teams`, `dim_players`, `team_form`; incremental models keyed on a unique key (`delete+insert`).
- T3.4 `done` (dbt docs generation not yet run) dbt tests: unique, not_null, relationships, accepted_values, plus custom tests (events per game, goals in play-by-play match the boxscore). Generate dbt docs.
- T3.5 `done` (2026-12-03; checked locally, first GitHub run happens when the user pushes) (after T3.1, T0.6) CI: `sqlfluff` and `dbt parse` in GitHub Actions without warehouse credentials.

### Phase 4: orchestration and data quality

- T4.1 `done` (full `airflow dags test` run succeeded 2026-12-03; the export to the app DB is the DAG's last task since T5.4) Daily DAG: land → load DuckDB raw → `dbt build` (via Cosmos, one thread) → DQ → export served tables to Postgres. DAG import tests in pytest.
- T4.2 `done` (checks run standalone via `python -m puckiq.quality`; wired into the DAG in T4.1) DQ task: row counts, freshness, duplicates, schema drift on raw JSON keys, null thresholds. Write results to `DQ_RESULTS`.
- T4.3 `doing` (DQ alert code + tests done; Airflow failure callback and the live forced-failure screenshot need the DAG and the user's webhook) Alerts to a Discord webhook (D6) via Airflow failure callbacks and DQ threshold breaches. Prove it with a forced failure and a screenshot in the Log. (The webhook URL goes to the Human queue and lives only in `.env`.)
- T4.4 `done` (after T4.1) Parameterized backfill DAG by season, safe to re-run.
- T4.5 `doing` (2026-12-03: Alembic baseline + migrations test done; the Our Model summary is a served table. Remaining: (1) move result grading into the DAG and export graded results, then remove `game_result_scraper`'s in-app thread (it grades the `predictions` rows behind `/api/accuracy` and the analytics page, so it can't go first); (2) check `MoneyPuckService` and `RosterService` call sites and serve what they compute from the pipeline instead; (3) run `alembic upgrade head` at container start instead of `init_db()` (a deploy change, so with T0.9)) (after T4.1) Point the FastAPI app at served Postgres tables only; remove pipeline code from the app; Alembic migrations for app tables.

### Phase 5: statistics and ML

- T5.1 `done` (after T3.3) Feature mart for shots (distance, angle, shot type, strength state, rebound, rush). Train an xG model (scikit-learn), evaluate on a held-out season, save log loss and calibration as files and a `ML_METRICS` table.
- T5.2 `done` (after T5.1) Score shots with the xG model in the pipeline; write to marts.
- T5.3 `done` (after T5.2, per D7) Game win-probability model: logistic regression on team xG for and against (rolling), goalie goals saved above expected, rest days, back-to-backs and home ice. Train on past seasons, test on a held-out season. Report log loss, Brier score and a calibration curve against two baselines: "home team always wins" and the current points/goal-diff/last-10 heuristic. Save metrics as files and in `ML_METRICS`.
- T5.4 `done` (2026-12-03) Serve the model's probabilities in the predictions table and the app. Remove the GPT-4o call, the regex percentage parsing and the `openai` dependency. Accuracy stats now measure the trained model.
- T5.5 `open` (only if round 3 Q1 picks b) Narratives with Claude Haiku 5.5: one daily batch inside the DAG, structured JSON output, generated only from the model's output and stats. Add a DQ check that fails if a narrative contains a number not present in its input. The user sets up Anthropic API billing (separate from a claude.ai subscription).

### Phase 6: documentation and resume

- T6.1 `done` (2026-12-03; data dictionary generated by `python -m puckiq.docs` from the dbt YAML + warehouse schema) Architecture diagram (mermaid), data dictionary from dbt docs, runbook (what to do when a DAG fails, how to backfill, how to rebuild the warehouse from S3).
- T6.2 `done` (generator; re-run after each change) Fill `metrics.md` with measured numbers only (Snowflake credits too, if T6.4 ran).
- T6.3 `doing` (2026-12-03: `private/resume.tex` updated; PDF not compiled yet, no LaTeX engine on this machine) (after T6.2) Update the resume from `metrics.md`. Claim only what is `done`. The resumes live in `private/` (excluded from git). The commented-out bullets in `private/resume.tex` were written for the old Snowflake plan: rewrite them for DuckDB + S3 (and add Snowflake only if T6.4 is `done`), uncomment each one only when its tasks are `done`, fill every `[N]` from `metrics.md`, and swap in the new PuckIQ heading. Resolve the two `% VERIFY` comments from T0.2's findings before any send.
- T6.4 `open` (optional, D14; after T3.4) One real Snowflake run: start the trial, `infra/sql/snowflake_setup.sql` (XSMALL warehouse, auto-suspend, resource monitor, storage integration written by hand), `COPY INTO` from S3, then `dbt build` with a `snowflake` target. Log run output and credits used.

## Skills to use

Only skills installed on this Claude instance (checked 2026-12-02). The old names (`everything-claude-code:*`, `engineering:*`) are not installed.

- `test-driven-development`: every code task (red, green, refactor; watch it fail first).
- `verification-before-completion`: before any `done`, Log entry, commit or resume claim.
- `systematic-debugging`: any failing test, failed DAG run or unexpected data.
- `grilling`: the Open decisions queue, in rounds.
- `domain-modeling`: `GLOSSARY.md` and `docs/adr/` (T0.8, T3.2, T1.4).
- `supabase-postgres-best-practices`: app-DB schema and Alembic migrations (T4.5), the Postgres export (T4.1).
- `sentry-security-review` and `find-bugs`: IAM, S3 access, secrets, auth code, before each phase's last commit.
- `research`: facts with a source (NHL API endpoints, MoneyPuck terms of use, first season with reliable shot locations, Snowflake trial terms if T6.4 happens), saved as Markdown in `docs/`.

## Human queue

- GitHub repo rename (SkateIQ to PuckIQ) and any Digital Ocean or Render changes. After the repo rename, the T0.5 leftovers can follow: the GitHub URL in `api_utils.USER_AGENT` (and the allowlist in `tests/test_rename.py`), the Docker Hub image `aoa29/skateiq`, the server path `/opt/skateiq` and webhook `deploy-skateiq` (best done on the new droplet, T0.9), and the deploy files.
- Any merge into `main` (it triggers the Digital Ocean deploy).
- AWS bucket and IAM credentials (T1.2). Type them yourself.
- Snowflake trial signup and credentials, only for the optional T6.4. Type them yourself.
- Discord webhook URL for alerts (D6). Type it into `.env` yourself.
- New Digital Ocean droplet and GitHub deploy secrets (T0.9).
- Anthropic API key with billing, only if T5.5 happens.
- Final OK before any push.
- Before any merge to `main`: the old deploy scripts (`deploy.yml`'s SSH fallback, `deploy-webhook.sh`, `deploy.sh`) run plain `docker-compose`, which reads the root `docker-compose.yml`. Point them at `docker-compose.prod.yml` as part of T0.9.

## Log

### 2026-12-02 · T0.1 · baseline (done)

- Cloned github.com/A71as/SkateIQ to `C:\Users\Atlas\Coding\SkateIQ` at `main` 97e2b44. Created branch `puckiq-pipeline`.
- Environment: Python 3.13.6, local `.venv` (already gitignored), `pip install -r requirements.txt` (resolved Pydantic 2.x).
- Finding: on `main` the suite did not run. Collection failed with `PydanticUserError: regex is removed. use pattern instead` (`validators.py:160`). The code was written for Pydantic v1, but `requirements.txt` installs v2.
- Fix: `validators.py` swaps `Field(regex=...)` for `Field(pattern=...)` in 5 places, with the same patterns. No test changed. `@validator` (v1 style) still runs on v2 with deprecation warnings; migrating it to `@field_validator` is left for later.
- Evidence: `.venv\Scripts\python.exe -m pytest test_suite.py test_accuracy.py -q -p no:warnings` → `38 passed in 4.89s`.
- Metrics: baseline tests = 38 collected (37 in `test_suite.py`, 1 in `test_accuracy.py`), all passing after the fix. Bare `pytest`: `38 passed, 9 warnings in 4.78s`. Caveat found in the plan audit: the `test_accuracy.py` test cannot fail (see T0.2a), so the honest count is 37 real tests until T0.2a lands.

### 2026-12-04 · Server cutover: DAGs unpaused; data_quality ran out of memory (fixed)

- Server remote now `https://github.com/A71as/YunoPuck.git`; deployed `77174e4`. Local Airflow confirmed off (WSL and Docker stopped, nothing set to start it). `yunopuck_daily`, `yunopuck_picks` and `yunopuck_game_time` unpaused on the server (backfill stays paused): the server is now the only writer of live picks.
- First daily run: `data_quality` failed with `OutOfMemoryException ... (2.0 GiB/2.0 GiB used)` at `quality.py:87`, the shot-coordinate check. Cause: it reads "the latest load" (loaded within a day of the newest), and the server's full rebuild loaded every game at once, so it unnested every play since 2009. Fix: pick at most `RECENT_GAMES = 300` newest games before unnesting. New test; bare `pytest` → `762 passed, 1 skipped`.
- That fix (`38b4a1b`) still ran out of memory on the server, at `quality.py:89`. Sorting rows that carry the payload, and DuckDB's `unnest(cast(payload->'$.plays' as json[]))` even one game at a time, need far more memory than the payload itself. A local repro (1,500 games, about 1 MB each) failed the same way under a 300 MB cap. Second fix: the newest 300 game ids come from the small columns, then each payload is fetched as text and its plays counted in Python. The same repro passed under a 100 MB cap (300 games in about 100 s; real payloads are smaller). Bare `pytest` → `762 passed, 1 skipped`; `ruff` clean. Not yet run on the server. The no-plays and keys checks scan every payload in DuckDB too. They passed on the server at 2 GB, but they fail on the repro at 1 GB and should be watched as the warehouse grows.

### 2026-12-04 · Games page (was Tonight): a pick for every calendar date; early picks are never graded (done; built by a T1 subagent, reviewed here)

- Renamed Tonight to Games (nav, title, heading); note under the date picker: "Picks and percentages are subject to change until puck drop."
- Calendar runs from the first date with a pick to today + 7 (`early_picks.AHEAD_DAYS`). Past dates: recorded picks (backtested, then live). Future dates and today before noon: early picks from `pipeline.forecast_ahead` (daily DAG, one batch per day, today's data) in `marts.early_predictions`, replaced each run; exported to `model_predictions` with `provisional = true` (Alembic 0006; the startup schema upgrade also adds the column). The official game-day pick replaces the early one in place; stale early picks are deleted. Cards show an "Early pick" badge.
- Record integrity: early picks never reach `sync_app_picks`; `/api/analyze` returns an early pick read-only (no `store_prediction`, no cache). Tests prove the graded table is identical with and without early picks; checked in the local preview too (0 graded rows after opening an early pick).
- Not verified: a lineup-aware model through `forecast_ahead` end to end (no warehouse on this machine; tests use fixtures). `forecast_ahead` makes 8 `/score` requests per daily run.
- Evidence: bare `pytest` → `761 passed, 1 skipped`; ruff clean.

### 2026-12-04 · Trade Block shows a work-in-progress notice (user's call; full page kept behind a switch)

- Research: no free, permitted source for per-player contracts. The NHL API has none; CapFriendly closed in 2024; scraping Spotrac/PuckPedia/CapWages is off the table; CapWages sells an API ($25/mo or $280/yr; cap hit, AAV, seasons, expiry status) whose terms for a free site weren't confirmed. User chose free parts only, then: don't worry about the page; show a work-in-progress notice.
- `/trade-block` renders `templates/trade_block_wip.html` (what the page will show, and why it isn't live) unless `YUNOPUCK_TRADE_BLOCK=live`. The finished page, its data flow and its tests are unchanged; its page tests set the switch. `data/cap_ceiling.csv` now has the official ceilings ($95.5M 2025-26, $104.0M 2026-27, $113.5M 2027-28 projected) with a source note.
- Evidence: bare `pytest` → `735 passed, 1 skipped`; ruff clean; page checked in the local preview.

### 2026-12-04 · Site review, part 1: team view on Tonight (done; built by a T1 subagent in this checkout, reviewed here)

- When a team is picked, Tonight shows: today's game (opponent, time, home/away, venue) or "No [Team] game today. Next game: [Opp] on YYYY-MM-DD."; then the league schedule; then season analytics (top skaters by Game Score with on-ice xG +/- per 60, both labeled; goalies with SV%, GSAx, GSAx/60; team record, GF/GA, 5v5 xGF% and CF%, PP%, PK% with sources). Neutral shows none of it.
- New: `team_view.py`; `GET /api/teams/{abbrev}/next-game` (NHL club-schedule-season, 4 h cache per team, preseason skipped) and `GET /api/teams/{abbrev}/season` (app DB only); `venue` on `/api/games`. Team stats: NHL stats API team summary lands daily (one request) → `raw.nhl_team_summary` + MoneyPuck `teams.csv` → `mart_team_season_stats` → `team_season_stats` (Alembic 0005). Players reuse `trade_block_players`.
- Field names checked against the live APIs (one request each): NHL `powerPlayPct`/`penaltyKillPct` are fractions; schedule has `venue.default`, preseason `gameType` 1; MoneyPuck has `shotAttemptsFor/Against`. All 32 teams matched across both sources.
- Evidence: bare `pytest` → `734 passed, 1 skipped`; ruff clean; local preview checked with NYI (playing) and BOS (not playing), no console errors.

### 2026-12-04 · Record team chart scrolls; footer says educational use only (done)

- By Team chart scrolls in a 300 px box so the By Month and By Team cards line up; longest team name no longer clipped. Footer drops the GitHub link and adds "For educational purposes only. Not for gambling". Commit `0f4f84d`; `698 passed, 1 skipped`.

### 2026-12-04 · Why this pick: the lead supports the pick (done)

- The lead is the strongest factor for the picked team; a factor for the other team shows as "Working against"; plural possessives fixed ("Islanders'"). One old test pinned the old behavior and was updated to the user's new rule (its docstring says so).

### 2026-12-04 · Site review, part 6: Trade Block page (done; data columns from MoneyPuck lines/goalies still to confirm on a real landing)

- Page, schema (`docs/trade_block_schema.md`), dbt marts, Alembic 0004, export in the daily DAG. `data/contracts.csv` and `data/cap_ceiling.csv` are hand-kept and still empty.

### 2026-12-04 · Site review, parts 2, 4, 5: Tonight reasons, Record charts, How it works (done; built by T1 subagents in worktrees, reviewed and merged here)

- **Tonight "Why this pick"** (d20c276): at forecast time each pick stores a `context` JSON (new column on `marts.forward_predictions` and `model_predictions`, Alembic 0003) of pre-game facts: last-10 record and goals, xGF% over the last 10, rest/back-to-back, head-to-head this season and last, projected starter's SV% over his last 15 starts, and each factor's impact (coefficient × standardized input). `pick_explanation.py` writes a lead sentence on the biggest factor plus up to 3 labeled bullets with both teams' numbers; no model citation. Skipped, no honest source: special teams (no power-play data in the marts), injuries. Older picks have no context and fall back to Elo/xG/rest bullets. Caveat: game-time re-picks keep the first pick's context.
- **Record** (a0951cb): rolling 50-game accuracy with a 7/30/season toggle and a dashed home-team line; Performance by Confidence Level = tier bars with counts + calibration curve with a diagonal; month and team charts with axis titles, tooltips with counts, ≥12px text, token colors, reduced motion respected; tables kept.
- **How it works** (a0951cb, a4d6fcb): title-case sections, numbered methodology, a labeled list of every model input.
- Evidence: bare `pytest` → `637 passed, 1 skipped, 6 warnings`; `ruff check .` clean. Not yet checked in a browser with real picks (this device's app DB has none).

### 2026-12-04 · Site review, part 1: copy fixes and the "0 automated checks" bug (done)

User's site review (6 parts; order chosen: copy first, then Tonight explanations, team view, Record charts, How it works, Trade Block). Cap data: hand-kept contracts CSV. Impact metrics: both on-ice xG +/- per 60 and MoneyPuck Game Score, each labeled.
- Bug: How it works said "0 automated checks". It counted rows of the latest `marts.dq_results` run, and the server's warehouse had none when the summary was built. The typed-in "37 data tests" was stale too (dbt has 40). Fix, test-first: `quality.CHECK_NAMES` lists the 6 checks (a test keeps it in step with `run_checks`); the summary gets `checks` = those plus the test count from dbt's `manifest.json` (`DBT_TARGET_PATH`). Copy: "Data validated through {total} automated checks daily." (46 today), without the pipeline/alerts wording.
- Record: "When the model is surer" → "Performance by Confidence Level".
- Evidence: summary, pages and quality tests `47 passed`.

### 2026-12-04 · dbt fits the 4 GB server: the loader splits each game's JSON in batches

- Cause, measured on a copy of the full warehouse at 1500MB and 2 threads: anything that pulls a large piece out of every whole payload (~140 KB per game) runs out of memory: unnesting `plays` or `rosterSpots`, copying a list out, even a dozen scalar fields at once. One scalar field or `json_keys` fits.
- Fix: `Warehouse.split_lists` (run at the end of every load, 500 games per transaction) writes `raw.plays` and `raw.roster_spots` (one row per element) and `raw.games` (the payload minus both lists, ~1.4 KB). `raw.split_games` records which loaded version is split, so reloads re-split and an existing warehouse is backfilled on its next load. `stg_plays`, `stg_roster_spots` and `stg_games` read those; `stg_games` stays a view (the incremental test needs it live). The quality check reads the plays length in place.
- Tried and dropped: `stg_games` as a table (still read every whole payload, and broke the incremental test).
- Evidence: on a copy of the full warehouse under a 1500MB cap, the backfill split 24,880 games (6,592,541 plays, 995,071 roster spots) in 54 s, peak 1.76 GB on 16 threads; `dbt build` PASS=52 ERROR=0 in 16 s, peak 1.6 GB. Every mart matches the old build (games, 1,696,129 shot attempts, 4,001 players, team games, player seasons). `pytest` → 598 passed, 1 skipped. Not yet run on the server.

### 2026-12-04 · First boot, second failure: dbt killed for running out of memory

- The rerun of `first-boot.sh` reloaded every lake file (its `warehouse rebuild` starts over), then the kernel killed dbt at 2.8 GB: the server's `.env`, copied from `.env.example`, capped DuckDB at 20 GB on a 3.8 GB machine, so it never spilled to disk.
- On the server: the cap went to 1500MB (five dbt steps then hit DuckDB's own limit), then 2200MB with the Airflow API server and DAG processor stopped for the boot (the DAGs are paused). The `.env` was backed up first (`.env.bak-20261204`, root, 600); only that line changed.
- In the repo: compose defaults the server cap to 1500MB, `.env.example` documents the variable with no value, and an empty value means the default in the warehouse code and the dbt profile (tests in `test_compose_prod.py`).
- Still out of memory at 2 GB, even with one DuckDB thread: `stg_plays` is a view that unnests every game's JSON, and a chunk of ~2,000 games' plays doesn't fit. Needs a real fix (build the plays table in batches); not done.
- dbt isn't needed for the site: the record comes from the restored app picks and the model's picks from the export. Restore and export then failed on Postgres: `game_date` is varchar(10) and old rows held '2025-10-31 00:00:00' (SQLite never checked). Both paths now write YYYY-MM-DD (`ops._app_value`, the export casts to date; `test_ops.py`).
- Evidence: `pytest` → 592 passed, 1 skipped.

### 2026-12-04 · D28 · Team colors are color-blocked; final games no longer promise a pick

- Before: a team tinted the whole page one hue in dark and light shades and the secondary color went unused, so teams sharing a hue looked alike (Devils and Hurricanes have the same red and black).
- Now: band, stripes, ground and accent per team. Examples: Devils red band, white stripe, black page; Hurricanes black band, red and gray stripes, gray page; Stars green band, silver stripe, neutral page; Wild wheat band, red and green stripes, forest-green page. Closest pair 0.17 (Kings and Senators).
- Nav text, wordmark and active link take the band's ink and mark colors (4.5:1 and 3:1, tested for all 32 teams and neutral). Neutral: boards band over the rink's red and blue lines.
- Bug from the live site: games already live or final said "The pick posts at noon ET" when they had no pick; the card now checks the game state. Short links in ledes no longer break across lines ("How / it works").
- Evidence: `pytest` → 589 passed, 1 skipped; browser check of Devils, Hurricanes, Stars and Wild.

### 2026-12-04 · D27 · Site leads with the record; Tonight · Record · How it works

- `site_record.py` builds the record from graded picks only: per season (games, called right, home-team rate, edge, backtested vs live), the headline (this season so far, else all graded picks), months (under 30 games are table-only: Sep 2026 had 8 and Dec 2026 had 11, and an 82% month from 11 games is luck), calibration bands of the picked side's chance, teams with at least 5 games, the last 10 results.
- Tonight (`/`) shows the record before any script runs; cards show the pick, the chance, a result pill and "Why this pick". `/api/picks/{date}` reads model picks, then recorded picks (settled ones keep their recorded chance; past dates fall back to graded backtests), and never writes. Cards no longer call `/api/analyze`, which refused started games (423).
- Record (`/record`): season table with an all-seasons row, month / calibration / team charts each with a table view, latest results. How it works (`/how-it-works`): the steps carry the facts; "What the numbers mean" separates the record, the test before launch and live picks; the Hiring/Engineer section and the locked-picks table are gone.
- Mobile: the nav wraps to three rows on a phone, so it is solid and pinned only from 48rem up.
- Local numbers (skateiq.db): 2026-27 60.5% (446 games, home 51.6%); 2025-26 54.4% (1,312, home 52.2%); all 56.0% (1,758, home 52.0%).
- Evidence: `pytest` → 546 passed, 1 skipped; browser check of Tonight (desktop and 375px), Record and How it works.

### 2026-12-04 · First boot on EC2 failed at dbt: the root-only .env (fixed in code)

- First boot rebuilt the warehouse from S3 (`loaded 24880, skipped 0`), then `dbt build` failed: `PermissionError: [Errno 13] Permission denied: '/opt/yunopuck/.env'`.
- Cause: dbt's CLI runs `load_dotenv(find_dotenv(usecwd=True))` on import and finds the server's `.env` (root, mode 600) in the mounted repo; the Airflow containers run as uid 50000. Our `database.py`, `config.py`, `auth.py`, `nhl_daily_predictions.py` and `migrate_live_scores.py` call `load_dotenv()` too, and the next steps (restore, export) import `database`.
- Fix, test-first: `pipeline.dbt_build` runs dbt from an empty temp folder (the real-dbt tests in `tests/test_dbt.py` still pass); a new `local_env.load_local_env()` skips a `.env` the process can't read. Compose already passes every value the containers need, so nothing is lost.
- Evidence: `pytest` → 529 passed, 1 skipped.

### 2026-12-04 · Site: logo still said PUCKIQ; design audit with the skills from the imported tweets (done)

User: "site still shows PuckIQ instead of yunopuck, audit the site aesthetic as well".
- **Logo:** the SVG wordmark was `PUCK<tspan>IQ</tspan>`, so the rename's text search missed it. Now `YUNO<tspan>PUCK</tspan>`. New tests strip the markup and check the visible text of every template.
- **Domain:** yunopuck.com resolves to the Elastic IP on the Wix nameservers, 8.8.4.4 and 1.1.1.1, but some 8.8.8.8 nodes still served the old Wix A records (185.230.63.x) on 2026-12-04 01:45 UTC. Browsers using those see the Wix "not connected" page until the old TTL runs out.
- **Skills used:** impeccable (craft floor), unslop-anything (detector `detect.js` plus the web tells), reskin-ui's banned list, on top of the 2026-12-03 web-design-guidelines, dataviz and good-css pass. Pages checked in the browser at 1280 and 375 wide.
- **Fixed (each with a test written first and seen failing):**
  - "This week" on the predictions page showed 1758 of 1758: the 7- and 30-day windows filtered on `created_at`, and backtested rows were all written on the backfill day. They now filter on `game_date`; the tile reads "Graded this week" (47 locally).
  - Accuracy by team dropped each name's first word ("York Rangers", "Bay Lightning"). Full names now, and the chart spans the row.
  - Browsers kept the old CSS and JS after a deploy (StaticFiles sends no Cache-Control). Every local asset URL now carries a hash of the file (`asset()` in `site_pages.py`).
  - Eyebrow labels above 7 headings removed (impeccable bans them). One-sided accent bars on tiles, stat cards, the callout, the CTA and the dialog replaced with a full border; the callout is a tint.
  - Small labels (tile and stat labels, Home/Away, table headers) are sentence case instead of tracked capitals. The display face keeps its caps in the nav, buttons and headings.
  - Each game card's button is secondary: 12 full-width accent buttons on one screen meant none stood out.
  - "Something went wrong" became "Couldn't load this pick", with the cause and a next step.
  - Selection, caret, form accents and scrollbars use the palette.
- **Kept on purpose:** the 01-04 steps on /model (the order is the information), the condensed capitals in the display face (the scoreboard look), the stat tiles (the numbers are the product).
- **Open, needs the owner's call:** `/api/analyze` returns 423 for any game that has started, so a pick disappears from its card at puck drop. Serving the stored pick read-only would fix it, but it touches the lock logic. On a phone the games start below the first screen (hero plus four tiles above them).
- Evidence: `pytest` → 525 passed, 1 skipped.

### 2026-12-03 · Backtest 2025-26 and 2026-27 onto the analytics pages; live picks recorded and graded daily (code done; real run pending on the first device)

User: "use the model to run through the 25-26 season and up to the 26-27 season to populate the analytics page and also run predictions for todays matches going forward". User chose to run it on the first device (it holds the models, every season and the forward test) and a small "backtested" note on the pages.
- `puckiq.ml.backtest`: the saved win model replays the chosen seasons with the live forecast's pre-game features, up to the first day of `marts.forward_predictions`. Refuses seasons the model trained on. Writes `marts.backtest_predictions`, never the forward-test table, so the live record stays live-only.
- `pipeline.export_predictions` now also syncs model picks (backtested and live) into the app's `predictions` table, which the accuracy tiles and analytics charts read, and grades them from `marts.fct_games`. An existing pick is never rewritten, only graded. Site-made rows are matched by names + date only when they have no game id. The daily DAG's existing `export_predictions` task therefore records and grades each day's live picks (the result scraper was never scheduled in the app).
- Predictions and Analytics pages show "Picks through <date> are backtested: made later by the same model, using only data from before each game" when backtested rows exist.
- Test-first: `tests/test_backtest.py` (7 tests, red first), including a leak check (a pick's probability is the same with its own and later games removed). Plus 2 page tests. Bug found by the tests: DuckDB 2 needs `fetchall()` instead of `fetchone()` before the next statement on a connection.
- Evidence: bare `pytest` → `449 passed, 1 skipped, 1 warning`; `ruff check .` clean. Not run on real data here (this device has no trained model). On the first device: `git pull`, then `python -m puckiq.ml.backtest` (runbook: "Backtest picks for the analytics pages").

### 2026-12-03 · Site: the whole palette follows the picked team, not just the accents (done)

User: "the entire site palette should change". Test-first (tests/test_team_themes.py, red first: 70 failing).
- `team_themes.theme()` now also returns page, cards, header band, text, muted text, links and signal colors. They are dark and light shades of the team's hue: the primary, or the secondary when the primary is nearly black, white or gray (Seattle gets sea blue, LA a neutral gray). Devils pages are deep red, Stars deep green, Bruins dark gold.
- Contrast is checked against each team's own page and cards: body text ≥ 7:1; muted text, links, win and loss ≥ 4.5:1 on all three surfaces; accents as before. Win stays green and loss stays red for every team.
- When a team's primary vanishes on its own-hue page and the other color is gray or white, the primary is lightened instead (Stars green, not gray; Leafs blue, not white).
- Neutral theme (no team picked) is exactly tokens.css, pinned by a test. New tokens `--link` (links + focus ring) and `--head-top` (header gradient). The modal backdrop and the mobile `theme-color` follow the page color.
- Evidence: full suite 440 passed, 1 skipped; ruff clean. Rebuilt the app container and checked NJD, DAL, BOS (Predictions) and SEA (Our Model) in the browser; meta theme-color = `#0A1C1C` = `--boards` on SEA; no console errors.

### 2026-12-03 · D26 · Renamed to YunoPuck; puckiq.com checked for training data; first boot fixed

- puckiq.com (read 2026-12-03, no login): a volunteer site (WoodMoney quality-of-competition tiers, WOWY, shift charts, relative-to-teammate rates; seasons back to 2014-15). Data source not stated (NHL shift data, by inference). A CSV link exists on /woodwowy but needs a per-player parameter; no API, no bulk download, no terms of use, robots.txt is 404. Not used: there is no stated permission for automated access or reuse, and its quality-of-competition tiers would need asking the operators first.
- Rename (D26): `src/puckiq` -> `src/yunopuck`, `dbt/puckiq` -> `dbt/yunopuck`, `dags/puckiq_*` -> `dags/yunopuck_*`, and the text of 102 tracked files, by a script that protects the allowed identifiers. `tests/test_rename.py` now forbids both old names outside those identifiers and in tracked paths (red first: 9 of 10 failing). The local warehouse was copied to `warehouse/yunopuck.duckdb`; `puckiq.duckdb` stays as a backup.
- First boot on the server failed: `lake-check` and the Airflow services both built `puckiq-airflow:prod` and Docker's parallel export failed with "already exists". `lake-check` now reuses the image (`pull_policy: never`, no build). Test-first: `test_each_image_is_built_by_one_build_config`. Also, SSM's AWS-RunShellScript runs `sh`, which rejects `set -o pipefail` (first attempt), and the 15-minute exported sign-in stopped the first lake copy after 5,007 files; `aws s3 sync` finished it (25,005 files, 2,923,733,342 bytes, equal to this PC). Backup `2026-12-04T0055Z` is in S3.

### 2026-12-03 · D25 · Server moves to AWS EC2 with an IAM role (written and checked; not launched)

User: "Yes, switch to EC2".
- `infra/aws/server.yml` (CloudFormation): IAM role (ListBucket on the lake prefix, Get/Put under it, no delete; plus AmazonSSMManagedInstanceCore), instance profile, security group with 80/443 only (no SSH: Session Manager), launch template (Ubuntu 24.04 from Canonical's SSM parameter, IMDSv2 required with hop limit 2 so containers get role credentials, encrypted 30 GB gp3), the instance, an Elastic IP. User data clones the repo and runs `infra/bootstrap-server.sh` (renamed from `bootstrap-droplet.sh`; it also writes the lake URL into `.env`). `aws cloudformation validate-template` accepts it. Default type c7i-flex.large: `describe-instance-types --filters free-tier-eligible=true` lists it as the free plan's 4 GB type.
- `infra/docker-compose.prod.yml` no longer takes `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`; `infra/aws/pipeline-policy.json` is gone (the role's policy lives in the template).
- Bug found against the real bucket: botocore reads `AWS_DEFAULT_REGION`, not `AWS_REGION`, so s3fs signed for us-east-1, was redirected to us-east-2, and the retry failed ("No AWSAccessKey was presented"). `lake.s3_storage_options` now passes the region. Test-first: `tests/test_lake_options.py` (4 tests, 3 red first). With the fix, `Lake('s3://<bucket>/lake').list('')` works from this PC using `aws configure export-credentials --profile puckiq` (the `aws login` provider itself needs `botocore[crt]`, not installed).
- Tests: `tests/test_compose_prod.py` rewritten for D25 (20 tests, red first: missing template and script, keys still in compose). `test_rename.py` allows the clone's folder name `Coding\SkateIQ`, an outside identifier like the GitHub repo name.
- Docs: `docs/droplet-setup-guide.md` became `docs/aws-setup-guide.md` (Session Manager, one CloudFormation command, no keys); runbook section "Run it on AWS"; README deployment line says not yet launched.
- Evidence: bare `pytest` → `501 passed, 1 skipped`; `ruff check src tests dags scripts` → clean.
- Not done: the stack isn't launched; `deploy.yml` still targets Digital Ocean (needs the user's OK); the unused IAM user `puckiq-pipeline` and policy `puckiq-pipeline-lake` still exist in AWS.

### 2026-12-03 · D24 · AWS project checked: S3 lake in us-east-2, pipeline IAM user allowed

User set up the AWS Agent Toolkit (AWS CLI profile `puckiq`, new AWS experience project, free plan, Region us-east-2).
- Free plan: $100 credit, ends 2027-06-03 (`aws freetier get-account-plan-state`). The project must move to the paid plan before then or it is closed with the lake in it. Recorded in the droplet guide, step 2a.
- `aws iam simulate-principal-policy` on the signed-in role, with `aws:RequestedRegion` set: in us-east-2, s3 CreateBucket / PutBucketPolicy / PutBucketVersioning / PutLifecycleConfiguration / PutObject / GetObject / ListBucket and iam CreateUser / CreateAccessKey / PutUserPolicy are all `allowed`; iam CreateGroup is `explicitDeny`. In us-east-1 every S3 action is `explicitDeny`. So the guide's plan (bucket, lifecycle, least-privilege IAM user with an access key, no console, no group) works, and only in us-east-2.
- AWS's managed policies for projects (docs page scps-and-rcps-for-projects) also deny IAM login profiles and identity providers, and Glacier storage classes on the free plan. None is used.
- Region switched to us-east-2 in `.env.example`, `infra/docker-compose.prod.yml` and the guide (commit 94004e0). Nothing was created in AWS.

### 2026-12-03 · D24 · Ready to move off this machine: backups, droplet stack, scripts (no accounts yet)

User: "Let's assume the 1 droplet plan, continue with development". Docker isn't installed in this environment, so the stack is checked statically. It hasn't been started.
- **`src/puckiq/ops.py`** (`python -m puckiq.ops backup | restore [--stamp] | sync-lake --to s3://...`).
  - **Backup** writes `backups/<stamp>/` plus `backups/LATEST.json` to the lake:
    - Warehouse Parquet (via DuckDB, no pyarrow): forward picks, game-time updates, backtested picks, the metrics history.
    - Every model artifact (`model.pkl` is git-ignored).
    - App tables `predictions`, `model_predictions`, `model_summary`. User accounts are left out (password hashes stay on the server); restored picks lose the user link.
  - **Restore** only adds:
    - Rows by primary key, and the history by full row.
    - Missing files only; differing files are reported as `conflicts`.
    - On Postgres, it moves the id sequences past the restored ids. That path isn't verified yet: it needs a real Postgres.
  - **`sync-lake`** copies files the destination lacks or holds at a different size. Resumable.
  - Tests: `tests/test_ops.py` (6, red first). Mutation checks: removing the file guard or the pick guard fails a test.
  - **Rehearsal on real data** (scratch lake, then deleted):
    - Backup took 0.2 s: 16 live picks, 1,758 backtested, 59 metrics, 10 model files, 1,783 + 16 + 1 app rows.
    - Restore into empty files gave identical live picks, an identical `model.pkl` (sha256) and identical app picks.
    - A second restore added 0 rows and 0 files.
- **`PUCKIQ_ARTIFACTS`:** models can live outside the read-only repo (`pipeline.artifacts_dir()`; the training CLIs default to it).
- **DAGs:** `puckiq_daily`, `puckiq_picks` and `puckiq_game_time` each end with `backup`.
- **`infra/docker-compose.prod.yml`** (standalone, so no RustFS secrets or Compose merge tags are needed on the server):
  - Caddy on 80/443 is the only public port. The app has no published port, so `FORWARDED_ALLOW_IPS=*` is safe and gives real per-client rate limits.
  - The Airflow UI and Postgres are on the droplet's 127.0.0.1.
  - Lake: AWS S3 (empty endpoint), with a `lake-check` preflight that never creates buckets.
  - State in the `puckiq_data` volume (warehouse, artifacts, summary).
  - DAGs start paused until the cutover.
  - The app runs `alembic upgrade head` before it serves.
  - Every secret is `${VAR:?}`.
  - Tests: `tests/test_compose_prod.py` (13). Mutations checked: a defaulted secret, a public 8080, unpaused DAGs.
- **`infra/caddy/Caddyfile`:** automatic HTTPS for `PUCKIQ_DOMAIN`, HSTS, nosniff.
- **`infra/aws/pipeline-policy.json`:** List/Get/Put on the bucket prefix only, no delete. `lake-check` lists the prefix, not the bucket root, which the policy would refuse (found while writing the policy; test).
- **Scripts:**
  - `infra/bootstrap-droplet.sh`: Ubuntu packages only, no `curl | sh`. Sets up ufw (SSH/80/443), 4 GB swap under 7 GB of RAM, and `.env` via `make_env.py`.
  - `make_env.py` is now standard-library only (a Fernet key is `urlsafe_b64encode(os.urandom(32))`).
  - `infra/first-boot.sh`: rebuild -> dbt -> restore -> score -> dbt -> exports. Idempotent; never unpauses.
  - `infra/deploy.sh`: `git pull --ff-only` plus `up -d --build`.
- **Docs:** runbook section "Run it on the droplet". It covers what the user creates, the one-time sync and backup from this machine, bootstrap and first boot, the cutover with one pick writer at a time, updates and rollback. Also a README line, and a droplet section in `.env.example`.
- **Not done:**
  - Waiting on the user: the S3 bucket and IAM user, the droplet, DNS.
  - `.github/workflows/deploy.yml` still calls the old webhook and `docker-compose` flow. Pointing it at `infra/deploy.sh` is a deploy change that needs the user's OK.
  - Unverified until the droplet exists: the stack actually starting, Caddy's certificate, the Postgres restore, and DuckDB/dbt memory on 4 GB.
- **Evidence:**
  - `pytest` -> `490 passed, 1 skipped`; the real `skateiq.db` and warehouse sha256 are unchanged by the run.
  - WSL `test_dags.py` + `test_ops.py` -> `25 passed`.
  - `ruff check .` clean.

### 2026-12-03 · D23 · Projected-lineup model is live (local), picks at noon ET, game-time re-pick

User: "Make the projected lineup model the live model".
- **Model:** `python -m puckiq.ml.winprob --select --lineups projected --train <15 seasons> --test 20252026`.
  - `--select` chose logistic again (validation log loss 0.65626, vs 0.65732 for the previous model).
  - 2025-26 test: 53.81% / log loss 0.6878 / AUC 0.564.
  - `metrics.json` records `features` and `lineups: projected`.
  - Backups (git-ignored): `ml/artifacts_backup/winprob_test_20252026_pre_lineups`, `warehouse/puckiq.pre-lineups.duckdb`, `skateiq.pre-lineups.db`, and a scratchpad copy of the resume.
- **Code:**
  - `winprob.model_features(model)` (from `feature_names_in_`; old models fall back to FEATURES).
  - `train_and_evaluate`/`select_and_evaluate(features=...)`.
  - `forward.predict_upcoming(..., lineups=)` refuses a lineup model with no lineup.
  - `backtest_predictions` uses the model's own features.
  - `pipeline.forecast`/`backtest` read the lineup mode from `metrics.json`.
  - `lineup.tonights_lineups` (one row per team for upcoming games).
- **Game-time decisions (NHL API only):**
  - `NHLClient.game_roster(game_id)` reads play-by-play `rosterSpots`. Before puck drop that's the active roster (about 23 per team), not the dressed lineup, and it never names the starter.
  - `projected_lineup_features(available=)` drops projected skaters who are off the roster. If the projected starter is off it, his place goes to the team's latest starter who is on it.
  - `pipeline.repick` compares the roster-aware pick with the *same model's* projected pick, so a model change is never taken for a game-time decision. It keeps the result in `marts.pick_updates` (latest update per game) only if the pick moved 2+ points or flipped.
  - `export_predictions` serves the update in `model_predictions` (model_version "... (game-time update)"). The graded `predictions` table and the forward test keep the noon pick.
  - Limitation (shown on the site and in the runbook): healthy scratches and which healthy goalie starts can't be seen before puck drop.
- **DAGs:**
  - `puckiq_daily` (10:00 UTC) no longer forecasts; it grades via export.
  - New `puckiq_picks` (noon ET: forecast -> export).
  - New `puckiq_game_time` (6 pm ET: repick -> export).
  - Both run on Eastern wall-clock time (`start_date` in America/New_York), so daylight saving doesn't move them. A first UTC version would have re-picked at 7 pm EDT, which is puck drop.
  - Test: `next_run_utc` is 17:00/23:00 UTC in January and 16:00/22:00 UTC in July. Red first, failing on the July value.
- **Backtest rebuilt:** deleted the 1,758 backtested picks (warehouse and app), then re-ran `python -m puckiq.ml.backtest`.
  - Result: 1,758 new. 2025-26 is 53.81% / 0.6878, matching the held-out test. 2026-27 to Dec 2 is 60.09% / 0.6637 (446 games).
  - The 16 live picks (made by the previous model this morning) and the 25 other app rows were untouched.
- **Dry run on a warehouse copy, tonight's 12 games, real NHL API:**
  - The forecast works.
  - The first `repick` version flagged 5 "updates" that were really the model change. Fixed: `game_time_updates`, with a test.
  - After the fix: 0 updates. Also fixed a datetime-precision merge bug (regression test).
- **Found and fixed a test-isolation bug** (from the served-summary slice): `test_pipeline_step_writes_the_summary_file` wrote a fake summary into the real `skateiq.db`.
  - An autouse fixture in `conftest.py` now points `database.engine`/`SessionLocal` at a temp file in every test.
  - Verified: the real summary's `generated_at` and row counts are the same before and after a full suite run.
- **Published:**
  - README table: every column recomputed on the same 10,102-game validation, plus a 2026-27 backtest row and a noise note.
  - The 59.7% validation row from the old analysis is replaced by 60.0%.
  - `metrics.md` regenerated (test accuracy 0.538, log loss 0.688, 470 tests).
  - Model summary re-exported. "Our Model" page copy and the predictions-page notice describe the noon pick and its limits.
  - Resume (private): test count 470.
- **Model versions:** retraining reuses the artifact folder, so `model_version` is now `<folder>@<trained_at>` (test, red first).
  - The 1,758 rebuilt backtest rows were relabeled to the new version.
  - The 16 forward picks made this morning keep `winprob_test_20252026`: the previous model. The lineup model's live record is every forward pick with the `@2026-12-03T22:18:09+00:00` version.
  - `forward_scorecard` still pools both models.
- **Isolation, checked properly:** the sha256 of `skateiq.db` and `warehouse/puckiq.duckdb` is the same before and after a full suite run.
- **"Live" means the local pipeline.** The Docker image excludes `warehouse/` and `ml/artifacts/` (`model.pkl` is git-ignored), and the server doesn't run the pipeline yet (T0.9). A merge to main changes code only, not the public site's numbers.
- **Not done:**
  - Nothing is pushed.
  - There's no freshness guard. The noon pick no longer waits for the 10:00 UTC load, so if `puckiq_daily` fails (Discord alerts) the picks use the previous day's data.
  - Tonight's 16 picks stay as the previous model made them.
- **Evidence:**
  - `pytest` -> `471 passed, 1 skipped`.
  - WSL `tests/test_dags.py` -> `19 passed` (after the conftest guard; lineup/forward/backtest import in the Airflow env).
  - `ruff check .` clean.

### 2026-12-03 · D21/D22 · Combining the two models; early-afternoon (projected) lineups — awaiting the user's publish call

User: "Tune 1-4 and continue with the strongest approach" (gate, blend, recalibrate, regularize).
- **Tuning (validation only: 8 season-forward folds, 10,102 games; log loss):**
  - current 0.66413; lineup-aware 0.66367.
  - Gate (use the lineup pick only when it differs by more than t): the best t of 0.005 scored 0.66366. That gain is noise; larger t was worse.
  - Blend: the best weight was 1.0, i.e. the lineup model alone.
  - Recalibration: slope 1.03, so the model isn't overconfident. Recalibrating made log loss worse (0.66391).
  - Regularization: the best C was 1.0, the default. Smaller C was worse.
  - **Nothing to combine: the lineup model already contains the current one.**
- **Leak found (advisor):** the actual starter and dressed lineup are only known at game time, so they flatter the early-afternoon pick D21 makes.
  - New `lineup.projected_lineup_features(shots, player_games, schedule)` assumes the previous game repeats: same starter, same skaters, each valued on his record through his last game. It never reads tonight's lineup, so it works for unplayed games.
  - `winprob.load_team_games(lineups=None|"actual"|"projected")` replaces `with_lineups`.
  - Tests: `tests/test_lineup.py` +3, red first. Red-green: letting the projection see tonight's own game fails both projection tests.
- **Projected vs actual features:** correlation 0.58 for goalie and 0.72 for lineup. Both models are trained on the 15 seasons, as deployed. Score on the 446 2026-27 games before the forward test, scored once:

  | | Validation acc / LL | 2025-26 acc / LL | 2026-27 acc / LL |
  |---|---|---|---|
  | current | 59.83% / 0.66413 | 53.66% / 0.68738 | 58.74% / 0.66566 |
  | lineup, projected (afternoon pick) | 60.01% / 0.66355 | 53.81% / 0.68779 | 60.09% / 0.66373 |
  | lineup, actual (game-time update) | 60.09% / 0.66367 | 54.12% / 0.6876 | 60.09% / 0.6638 |

  - Paired bootstrap on the log-loss difference (projected minus current):
    - 2025-26: 95% CI [-0.0016, +0.0024], P(better) 0.36.
    - 2026-27: 95% CI [-0.0057, +0.0018], P(better) 0.85.
  - **Neither gap is bigger than noise.** The projected model is better on validation and on 2026-27, and better on 2025-26 accuracy, but 0.0004 worse on 2025-26 log loss.
- **Strongest approach:** the lineup model trained on projected lineups. Its validation log loss is the best of every variant, and it's what the afternoon pick can actually know.
- **Not published** (D22 says "beats on both"). The publish decision is the user's. Live model, `metrics.md`, site and resume are unchanged.
- **Not wired yet:** training, forecast and backtest still use `FEATURES` only. Switching needs:
  - `lineups="projected"` in train, forecast and backtest; `backtest_predictions` hardcodes `FEATURES`.
  - The pick moved to early afternoon, and a game-time re-pick (DAG schedule).
- **Evidence:** `pytest` -> `459 passed, 1 skipped`; ruff clean.

### 2026-12-03 · D21/D22 · Lineup-aware win model: built and evaluated, not published

User: "We need to account for nightly roster deviations for things like injuries, scratches, starting goalies and train on that, and readjust the model based on this". Decisions D21 (NHL API only; early-afternoon picks, updated only on game-time decisions) and D22 (publish only if better on both validation and 2025-26).
- **Data:** every landed game already has the dressed lineup (`staging.int_player_games`, 995,071 player-games) and the goalie in net on each shot (`fct_shot_attempts.goalie_id`). No new downloads.
- **`src/puckiq/ml/lineup.py`**, with every value taken only from earlier games:
  - Starting goalie: the goalie on the first shot each team faces. His GSAx per shot over his previous 80 games is shrunk by 300 shots and expressed as goals per 30 shots.
  - Lineup delta: each skater's individual xG per game over his previous 40 games (shrunk toward 0.08), summed over the dressed skaters, minus the team's average over its previous 10 games.
  - These go into `winprob.LINEUP_FEATURES` (`diff_goalie_gsax`, `diff_lineup_delta`) via `load_team_games(with_lineups=True)`. They're off by default.
- **Tests:** `tests/test_lineup.py` (4; red first: module missing) checks the starter rule, that goalie quality never uses the game itself, that a missing scorer lowers the lineup, and the feature names.
- **Evaluation** (logistic, same training seasons; validation = 8 seasons season-forward, 10,102 games):
  - current: validation 59.83% / log loss 0.6641; 2025-26 test 53.66% / 0.6874.
  - lineup-aware, untuned (goalie window 40, shrink 500): validation 60.11% / 0.6638; test 53.81% / 0.6874.
  - Tuning on validation only, over 18 settings, left log loss between 0.66367 and 0.66397, so the settings barely matter.
  - lineup-aware, tuned (80 / 300 / 40): validation 60.09% / 0.6637; test **54.12% / 0.6876**.
  - Coefficients (standardized): lineup delta about 0.06, goalie GSAx about 0.03, Elo 0.33.
- **Decision per D22: not published.** It's better on validation (accuracy and log loss) and on test accuracy (+6 games), but test log loss is 0.0002 worse, and log loss is how this project selects models. Every difference is within noise (about ±1.4 points on 1,312 games). The live model, `metrics.md` and the resume are unchanged.
- **Not built, because the model isn't published:** the early-afternoon pick and game-time-decision updates (D21). They only change anything if the lineup model goes live.
- **Note:** the test was looked at twice (untuned, then tuned). Tuning used validation only.
- **Evidence:** bare `pytest` -> `456 passed, 1 skipped`.

### 2026-12-03 · Reproducible xG scoring: why the 2025-26 backtest disagreed with the held-out test

User: "Git pull the python -m puckiq.ml.backtest", then "Figure out then push".
- **Symptom:** after pulling the second device's backtest (3 commits), the backtest of 2025-26 said 53.9% while the held-out test (`metrics.json`, README, Our Model page) said 53.5%. Same 1,312 games and same model, but probabilities differed by up to 0.003, which flipped 7 picks.
- **Cause found by elimination:**
  - The feature code is shared (`game_table`), so the inputs had to have changed. The win model's inputs include team xG, and the daily `score` step rescores every shot, history included.
  - Rescoring on the GPU (as at evaluation time) didn't reproduce it either.
  - Two back-to-back runs differed from each other by up to 0.18 xG per team-game on GPU and 0.21 on CPU.
  - Root cause: `score._load` and `xg.load_shots` read shots with no `ORDER BY`. DuckDB's parallel scan returns rows in any order, and XGBoost's `subsample=0.8` then picks different rows, so every daily run quietly rewrote the xG history the win model reads.
- **Fix (test-first, `tests/test_reproducible_scoring.py`):**
  - `order by game_id, event_id` in `score._load`, and `order by all` in `xg.load_shots` (tied rows are identical).
  - `random_state=0` on both XGBoost factories.
  - Red before the fix: the order test and the seed test failed. The same-data test already passed, which confirms row order was the cause.
  - Real warehouse: two CPU scoring runs now differ by exactly 0.0 across 39,918 team-games.
- **Republished numbers:**
  - Backups first: `ml/artifacts_backup/winprob_test_20252026_pre_repro` (excluded locally), `warehouse/puckiq.pre-repro.duckdb`, `skateiq.pre-repro.db`.
  - Re-ran the runbook command `python -m puckiq.ml.winprob --select --train <15 seasons> --test 20252026` on the now-stable features. Logistic was still selected, with CV log loss unchanged to 4 dp. Held-out accuracy is **53.7%** (704/1,312; was 53.5%), log loss 0.6874 (unchanged to 4 dp), Brier 0.247, AUC 0.564. Baselines are unchanged: heuristic 52.9%, always-home 52.2%.
  - Rebuilt only the backtested picks: 1,758 rows in `marts.backtest_predictions` and the 1,758 app rows carrying the backtest note, all created an hour earlier from the unstable features. The 16 live forward picks and the 25 other app rows were not touched.
  - Result: the backtest and the held-out test now give **identical** probabilities for every 2025-26 game (max difference 0.0) and both say 53.7%. 2026-27 so far: 58.7% over 446 games.
  - `metrics.md` regenerated (accuracy 0.535 -> 0.537, tests 403 -> 452). The model summary was re-exported and the README's held-out row updated.
  - Not recomputed: the README's 8-season validation row (59.7%) comes from a separate analysis, run on the old (slightly different) xG features.
- **Superseded draft:** my uncommitted `grade_predictions` draft is in `git stash` (`stash@{0}`). The second device's `sync_app_picks` already grades live picks daily, so the draft isn't needed.
- **Evidence:** bare `pytest` -> `452 passed, 1 skipped`.

### 2026-12-03 · T4.5 (part) · Alembic for the app database; the model summary becomes a served table

User: "continue with development". The next open task is T4.5. With about 16% of the week's usage left before Friday, I did two self-contained slices and wrote down the rest.
- **Alembic:**
  - Added `alembic/` and `alembic.ini`. `env.py` targets `database.Base.metadata` and takes the URL from `DATABASE_URL` (or the caller's `sqlalchemy.url`). Batch mode makes later ALTERs work on SQLite.
  - `0001` is the baseline (users, predictions, model_predictions, accuracy_stats), autogenerated against an empty database and reviewed.
  - `tests/test_migrations.py`: `upgrade head` on an empty database matches the models exactly (checked with `compare_metadata`), and downgrade-to-base then upgrade round-trips. Both were red before `alembic/` existed. Red-green: adding an unmigrated `nickname` column to `User` failed the test, and removing it passed.
  - Runbook: `upgrade head` for new databases; `stamp 0001`, then `upgrade head` for databases `init_db()` already created. The app still runs `init_db()`; running migrations at container start waits for T0.9.
- **Served summary (decision Q6's swap):**
  - New `model_summary` table (one row, JSON payload) with migration `0002`. `export_model_summary` upserts it with `merge`, so a re-run keeps one row, and it still writes the JSON file as a fallback.
  - `/model` reads the table first and falls back to the file. An unmigrated database logs a warning and falls back instead of failing.
  - The page tests now override `get_db` with a temp database, so the local `skateiq.db` can't change their result.
  - Red-green: rendering without the database failed the new page test.
  - Real run: export into the local app database gave 1 row with 24,880 games and 12.4% improvement. `/model` with `PUCKIQ_MODEL_SUMMARY` pointed at a missing file rendered "24,880" and "12.4%" from the table.
  - The Compose scheduler already has the app's `DATABASE_URL`.
- **Not done (written into T4.5):** result grading still runs in the app (`game_result_scraper`) and feeds `/api/accuracy`. Removing it first would freeze the accuracy numbers, so the DAG has to grade first.
- **`metrics.md` regenerated:** passing tests 254 -> 403; nothing else changed. In `private/resume_target_DO_NOT_SEND.tex` (not committed), the test-count placeholder went 254 -> 403. The "served from Postgres to a public FastAPI app" part still waits for T0.9.
- **Evidence:** bare `pytest` -> `403 passed, 1 skipped`; `ruff check .` -> `All checks passed!`.

### 2026-12-03 · Site front end checked against the web-interface-guidelines, dataviz and good-css skills

User: "Make sure we are using the appropriate skills and libraries for the UI/front end development".
- **Skills used:**
  - `web-design-guidelines`: accessibility, forms, typography and theming rules.
  - `dataviz`: chart form, marks and table views. The palette validator was run: the only failing color was the gray in the home/away donut, which was removed.
  - `good-css`: hover only on hover devices, opt-in motion, outline focus, logical properties, native dialog.
- **Libraries:** no new dependencies; still Jinja2 and Chart.js 4.4.1.
  - Chart.js now loads with a `sha384` integrity hash. Its sha256 matched jsDelivr's published hash.
  - The "Why this pick" modal is now a native `<dialog>` opened with `showModal()`. That gives a real focus trap, an inert page and Escape for free; the old modal let Tab escape it. Page scroll is locked with `html:has(dialog:modal)`.
- **CSS:**
  - Every `:hover` sits in `(hover: hover) and (pointer: fine)`, and every pressable element has an `:active` state.
  - Anything that moves animates only under `prefers-reduced-motion: no-preference`. The global rule that zeroed every duration is gone.
  - Focus is shown with an outline (before, `outline: none` plus a box-shadow).
  - `scroll-padding-block-start` keeps the sticky nav from covering focus.
  - Headings use `text-wrap: balance`, and the CSS uses logical properties and `overflow: clip`.
  - The game cards lost their hover lift, because they aren't clickable.
  - Big stat numbers use proportional figures; tables keep tabular ones.
- **Charts:**
  - The 2-slice home/away donut was removed; the split is already in the stat tiles.
  - The team bars use one color instead of one per team.
  - The line chart is 2 px and unsmoothed.
  - Bars have rounded ends and no borders.
  - Hovering anywhere in a column shows its values, and points have larger hit areas.
  - Single-series charts have no legend.
  - Both calibration charts on `/model` have a "Show the numbers" table.
- **Markup and copy:**
  - The team picker's accessible name now includes its visible label "Your team".
  - The date input has a `name` and `autocomplete="off"`.
  - Dates and percentages follow the visitor's locale (they were hard-coded to en-US).
  - Copy uses typographic apostrophes, and the wordmark has `translate="no"`.
- **Not changed, on purpose:**
  - Tokens stay in hex. `team_themes.py` computes WCAG contrast in sRGB from them, and the tests check those values.
  - The scoreboard numerals stay in Barlow Condensed (dataviz prefers the body sans for hero numbers; the condensed face is the brand choice).
  - The dashed "perfect calibration" line stays: it's a reference line, not a grid.
- **Tests:** `tests/test_site_frontend_rules.py` (20). All 15 rule tests failed before the changes. Two failures were my test matching text inside CSS comments; the helper now strips comments.
- **Browser check:** the dialog is `:modal`, focus goes to Close, the page is locked, a real Escape closes it and focus returns to its button. On `/model`, Chart.js loads with SRI, both charts draw and the tables have 10 rows. `/analytics` draws its 3 charts.
- **Evidence:** bare `pytest` -> `399 passed, 1 skipped`; `ruff check .` -> `All checks passed!`.

### 2026-12-03 · Site revamp, Friday slice: hockey theme with team picker, team logos, "Our Model" page (done)

User: a senior front-end checklist for a three-part revamp (hockey UI, "Our Model" page, logos instead of emoji), then "Let's go through all the open questions and continue development". The checklist and the 10 decisions are in `docs/site-revamp-checklist.md`; its last section says what's done, partly done and not started.
- **Stack (Q10):** the pages moved from Python strings (`nhl_html.py`, `analytics_html.py`, both removed) to Jinja2 templates (`templates/`) and static files (`static/css`, `static/js`, `static/img`). Routes live in `site_pages.py`, which is installed into the app. `jinja2>=3.1` was added to `requirements.txt`.
- **Theme (Q1, Q2):** a dark "boards" palette by default, and a "Your team" picker that re-themes the whole site, stored in localStorage and applied before first paint. `team_themes.py` derives each team's accent, accent ink, accent text and bar color so that contrast passes WCAG (≥3:1 for shapes, ≥4.5:1 for text) for all 32 teams. The SVG puck wordmark takes the team's colors.
- **Logos (Q3):** NHL CDN SVGs keyed by abbreviation. If a logo fails, an abbreviation badge replaces it. The footer has the trademark disclaimer "not affiliated with or endorsed by the NHL" and the MoneyPuck credit.
- **"Our Model" (`/model`; Q4–Q7):**
  - Every number comes from `src/puckiq/site_summary.py`. The new last DAG task, `export_model_summary`, reads the same artifacts as `metrics.md` and writes `warehouse/model_summary.json` (overridable with `PUCKIQ_MODEL_SUMMARY`).
  - Hero: 24,880 games; xG 12.4% better than the baseline; win model 53.5% vs 52.2% for always-home on 2025-26 (the old heuristic's 52.9% appears in the text); 16 live picks locked, with "first results after tonight's games" until any are graded.
  - The page also has plain-language steps, xG and win calibration charts, the latest locked predictions, and four collapsed deep-dive sections. CTAs are GitHub and LinkedIn only.
  - `baseline_home_rate` (0.544) is the *training* home-win rate, so the summary adds a test-season `always_home_accuracy` (0.522).
  - Claims the repo can't back (a "rush" feature, "better calibrated", "six in ten") were removed.
- **Fixes along the way:**
  - The analytics page used `horizontalBar`, which Chart.js 3+ removed. Chart.js is now pinned at 4.4.1.
  - The accuracy tiles on `/` read `data.accuracy`, but `/api/accuracy` returns `overall` / `time_based`. The browser check below caught it (TypeError in the console), and it's fixed.
  - `/live-scores-test` returns 404 unless `PUCKIQ_DEV_PAGES=1`.
- **Tests:**
  - New: `tests/test_team_themes.py` (38), `tests/test_site_summary.py` (8), `tests/test_site_pages.py` (11).
  - `tests/test_rename.py` now checks the templates' titles.
  - `tests/test_dags.py` ends the chain with `export_model_summary` (12 passed in WSL).
  - Red-green for the summary: counting every graded game as correct failed only the grading test (2 vs 1).
- **Browser check (local app on port 8765):**
  - All three pages render.
  - Picking the Devils sets `data-team="NJD"`, saves it, and turns the accent `#CE1126`.
  - A logo with an unknown code falls back to its badge.
  - "Model prediction" shows a 51/49 bar in team colors.
  - The "Why this pick" dialog takes focus, closes on Escape and returns focus.
  - Both `/model` charts and all four `/analytics` charts render, and the deep dives start collapsed.
  - No sideways scroll at 375 px.
  - Not exercised in the browser: the neutral "Prediction not posted yet" notice (every game that day already had a prediction).
- **Known gaps:**
  - The Docker image leaves out `warehouse/`, so production `/model` says the numbers "aren't published yet" until the summary is wired into the deploy (T4.5 / T0.9).
  - Fonts come from Google Fonts; self-hosting them needs an OK to download.
  - Nothing is public until T0.9.
- **Evidence:** bare `pytest` -> `377 passed, 1 skipped`; `ruff check .` -> `All checks passed!` (after removing an unused import); `sqlfluff lint models tests macros` -> `All Finished!`.
- **Follow-up commit (same day), after a review pass:**
  - **Summary path:** the summary used to default to `<repo>/warehouse/`. The Compose stack mounts the repo read-only and keeps the warehouse in the `puckiq_data` volume (`PUCKIQ_WAREHOUSE`), so `export_model_summary` would have failed there. It now defaults to the warehouse file's folder in both the pipeline and the site. An empty `PUCKIQ_MODEL_SUMMARY` counts as unset, and `.env.example` leaves it commented out. Test written first, red before the change.
  - **Accuracy contract:** a new test pins the `/api/accuracy` shape that `static/js/index.js` reads. Red-green: renaming `overall` in the endpoint failed it, and restoring passed.
  - Checked that the footer's name and LinkedIn link match the résumé.
  - The Compose `app` service still doesn't mount the data volume, so serving the summary in a container is part of the T4.5 / T0.9 wiring.

### 2026-12-03 · T2.4 · MoneyPuck shot and team files landed and validated; every player id resolves (done)

User: "We continue on here, continue with T2.4".
- **Terms read first** (https://moneypuck.com/data.htm, about.htm, robots.txt on moneypuck.com and the download host peter-tanner.com). The data page says the data is free for non-commercial use, that MoneyPuck.com must be credited wherever it's shown, and that scraping anything *not listed* on the page needs their approval. robots.txt on both hosts disallows nothing. PuckIQ is a non-commercial portfolio project and downloads only listed files, one at a time, at least 3 s apart. Credit added to the README (Data sources), the module docstring and the architecture table. If PuckIQ ever becomes commercial, ask MoneyPuck first.
- Files (from the data page): shots `https://peter-tanner.com/moneypuck/downloads/shots_<year>.zip` (one CSV, 124 columns, unblocked attempts, regular season + playoffs, 2007-08 on; the current season updates nightly) and teams `https://moneypuck.com/moneypuck/playerData/seasonSummary/<year>/regular/teams.csv` (team x situation, 2008-09 on). `<year>` is the season's start year. Checked live before coding: HEAD on 4 shot files (17-20 MB each; ETag and Last-Modified present), one teams CSV (160 rows = 32 teams x 5 situations; its header repeats the `team` column), the shot data dictionary, and the 2026-27 shots zip (37,246 shots, 447 games). Fixtures: header + 5 real shot rows (one with goalie id 0) and header + 2 real team rows.
- `src/puckiq/moneypuck.py`: `validate_shots` (exactly one CSV in the zip, 21 required columns from the data dictionary, at least one row, every `season` equal to the file's year; an HTML page instead of a zip is rejected), `validate_teams` (11 required columns, same row and season checks; checks the raw header list because of the repeated column). `MoneyPuckClient` (new `api_utils.fetch_bytes`, retry with backoff, 3 s spacing) returns the bytes unchanged after validating. `land_moneypuck`: keys `moneypuck/shots/season=S/shots_<year>.zip` and `moneypuck/teams/season=S/teams.csv`, stored byte-for-byte; finished seasons already landed are skipped (`--force` re-lands), the current season is always re-landed (same key); team files start at 2008-09; a failed or invalid file is journaled to `_journal/moneypuck.jsonl` and nothing is written. CLI `python -m puckiq.moneypuck land|check-ids` (2020-21 skipped by default, per D11). `pipeline.land_moneypuck()` re-lands the current season and raises `MoneyPuckIncomplete` on any failure; in `puckiq_daily` it's another separate root task, so MoneyPuck being down never blocks our NHL pipeline.
- **Player id check** (`check_player_ids`, the part moved here from T3.2): MoneyPuck uses NHL player ids and short game ids (`20001`); the full NHL game id is `<start year> * 1,000,000 + game_id`. Real result over 19 seasons (2007-08 to 2026-27, 2,037,994 shots): **0 unmatched shooter ids and 0 unmatched goalie ids in every season** (16,813 shooter-seasons, 1,771 goalie-seasons). Unmatched games: 1,616 in total, all playoff games (checked for 2007-08, 2019-20 and 2025-26: `isPlayoffGame` = 1, ids start with `30`; our play-by-play lake is regular season only), plus 2026020447 in 2026-27, last night's game, which MoneyPuck has and our daily run hasn't landed yet. Regular-season game counts match exactly (1,230 / 1,082 / 1,312 in those three seasons). Goalie id 0 isn't an unknown player: it's an empty net or, in early seasons, an unrecorded goalie (2,757 shots in 2007-08 vs 400-1,000 a season later). The field was first called `empty_net_shots`; renamed `shots_without_goalie` because the data showed that name overclaimed. 84 shots have no shooter id (53 of them in 2019-20).
- Tests (`tests/test_moneypuck.py`, 15, all red first: module missing): season/key mapping; valid files and row counts; a renamed shot column, a wrong season, two CSVs in one zip, an empty CSV, an HTML page, a renamed team column are each rejected; raw bytes returned; 3 s spacing; landing writes the exact bytes; finished seasons skipped while the current season is re-fetched; no team request before 2008-09; invalid and failed files journaled with nothing written; pipeline step raises; CLI; the id check (one shooter left out of `dim_players` is reported, the goalie-id-0 row isn't). Two fixes to my tests: the CLI test patched `MoneyPuckClient` and then built its fake through the patched name; and the field rename above. Red-green: removing the season check failed exactly the wrong-season test; re-landing finished seasons failed the skip test (`landed 4`, expected 2); counting goalie id 0 as a player failed the id-check test; restoring passed all 15. `tests/test_dags.py` in WSL: red before the DAG change (`2 failed, 10 passed`), then `12 passed`.
- **Real run** (2026-12-03): `{'landed': 37, 'skipped': 0, 'failed': 0}` in 116 s: 19 shot zips + 18 team CSVs, 320 MB, every file validated before writing. Re-run: `{'landed': 2, 'skipped': 35, 'failed': 0}` in 5 s (only the current season's two files).
- Not done (no task asks for it yet): loading MoneyPuck into the warehouse or dbt.
- Evidence: bare `pytest` -> `318 passed, 1 skipped`; `ruff check .` -> `All checks passed!`; `sqlfluff lint` -> `All Finished!`.

### 2026-12-03 · T2.2 · standings, rosters and schedules land as daily snapshots (done)

User: "Pull from git and continue" (first device, after the second device's T0.5, T3.5, T1.1).
- Endpoints checked live first (one request each): `/standings/{date}` (32 rows, each with `seasonId`), `/roster/{team}/{season}` (forwards, defensemen, goalies), `/club-schedule-season/{team}/{season}` (every game, all game types). The captured payloads are now fixtures, trimmed to 3 teams / 3 games: `standings_2026-04-10.json`, `roster_NJD_20252026.json`, `club_schedule_NJD_20252026.json`.
- Keys (`lake.py`): `nhl/standings/season=S/date=D.json`, `nhl/roster/season=S/team=T.json`, `nhl/schedule/season=S/team=T.json`. These are snapshots: a re-run overwrites the same object.
- `NHLClient.standings/roster/club_schedule` validate the fields the pipeline relies on (team abbreviation and `seasonId`; player `id` and `positionCode`; game `id`, season, type, date, teams) and return the raw payload unchanged.
- `ingest.land_snapshots(client, lake, season, day)`: standings first, then the team list from the standings (so relocations need no hard-coded list), then roster and schedule per team. Standings from another season raise `SeasonMismatch`, and empty standings raise; both happen before anything is written. A failing team is journaled to `_journal/snapshots_<season>.jsonl` and skipped. CLI: `python -m puckiq.ingest snapshots --season S [--date D]` (exit 1 if any failed).
- `pipeline.land_snapshots()` (today, current season) raises `SnapshotsIncomplete` ("1 of 7 snapshots failed ...") so the task fails and alerts. In `puckiq_daily` it's a separate root task with no downstream: a roster hiccup alerts but never blocks land -> load -> dbt -> ... . The warehouse doesn't load snapshots yet (it lists only `nhl/play_by_play/`).
- Tests (`tests/test_snapshots.py`, 10, all red first for the missing feature): keys, validation (a roster without `goalies` and a schedule game without `id` are rejected), raw payloads stored per team, re-run overwrites (same key list, new content), season mismatch and empty standings write nothing, one failing team journaled while the rest land, pipeline step raises, defaults, CLI. One test expectation was my arithmetic error (7 landed; 1 standings + 2 rosters + 3 schedules is 6), corrected. Red-green: removing the season check failed exactly the mismatch test; catching only `ZeroDivisionError` failed the two failure-isolation tests; restoring passed all 10. `tests/test_dags.py` (Airflow in WSL): the new branch test failed before the DAG change (`1 failed, 10 passed`) and passed after (`11 passed`).
- **Real run** (2026-12-03, season 20262027): `{'standings': 1, 'rosters': 32, 'schedules': 32, 'failed': 0}` in 35 s (client's 0.5 s spacing). Re-run: 65 files before and after. Cross-check: all 32 teams have 84 regular-season games (the 84-game schedule starts in 2026-27), 1,344 distinct regular-season game ids, 806 rostered players, and all 446 play-by-play games landed so far this season are in the schedule.
- Docs: runbook failure rows for `land_snapshots`; architecture diagram and task table; README lake line.
- Evidence: bare `pytest` -> `303 passed, 1 skipped`; `ruff check .` -> `All checks passed!`.

### 2026-12-03 · T1.1 · local Docker Compose stack (written and checked; not yet run)

User: "T1.1 Docker Compose", then "RustFS" for the S3 server (D20).
- No Docker on this machine (not on Windows, not in WSL) and no Airflow in WSL, so this entry checks the stack without running it.
- **Deploy safety:** `deploy.yml`'s SSH fallback, `deploy-webhook.sh` and `deploy.sh` run plain `docker-compose` on the server, which reads the root `docker-compose.yml`. The new stack is therefore `infra/docker-compose.yml` (where the target layout puts it), and the root file is unchanged; a test pins its services to `postgres` + `app`. Moving the deploy to `docker-compose.prod.yml` is in the Human queue with T0.9.
- `infra/docker-compose.yml` (project `puckiq`): app `postgres`; `rustfs` (S3 on 9000, console 9001, health `/health` as in RustFS's own compose file); one-shot `lake-bucket` (s3fs creates `puckiq-lake` if missing); `airflow-db` (Postgres 16, separate from the app DB); `airflow-init` (`db migrate`); `airflow-apiserver`, `airflow-scheduler`, `airflow-dag-processor` (LocalExecutor, layout from Airflow 3.4.0's official compose file, which was downloaded and read); `app` (root Dockerfile). Every port binds to 127.0.0.1. Secrets are `${VAR:?}` (required, no default) from `.env`; `.env.example` gains a Compose section with blank values and the commands to generate them. The repo is mounted read-only at `/opt/puckiq` (the DAG tasks only read it: checked by grepping `src/puckiq` for writes, which only the training and docs commands do). The warehouse and dbt's target/logs live in the `puckiq_data` volume. The scheduler waits for the lake bucket and the app DB, because LocalExecutor runs tasks in the scheduler container.
- `infra/airflow/`: `Dockerfile` (`apache/airflow:3.4.0-python3.12`, tag confirmed on Docker Hub; pipeline packages installed next to a pinned `apache-airflow`; dbt in `/opt/dbt-venv`), `requirements-pipeline.txt` (from the pipeline's actual imports), `requirements-dbt.txt` (dbt-core 1.12.8, dbt-duckdb 1.11.1). Both pin `duckdb==2.0.1`, the version the warehouse was built with here, because both open the same file.
- Tests (`tests/test_compose.py`, 11), red first (file missing): services, every variable documented in `.env.example`, secrets required, no literal credentials, localhost-only ports, pinned images, startup order and health checks, the pipeline's env inside Airflow, read-only repo plus data volume, one DuckDB pin, root compose untouched. One fix to the test itself: it counted the escaped `$${HOSTNAME}` as a `.env` variable. Forced failures: a `:-changeme` default on a secret, `8080:8080` without 127.0.0.1, and `duckdb==1.4.0` in the dbt venv each turned exactly one test red (`1 failed, 10 passed`); restoring the file passed all 11.
- Schema check against the official compose-spec JSON schema (fetched from `compose-spec/compose-spec`): `infra/docker-compose.yml` and the root file are both valid. Control: an invalid `depends_on` condition is rejected, but a misspelled service key (`healthchek`) is not, so key names were checked by hand.
- Docs: runbook gains a "Local stack (Docker Compose)" section; README roadmap lists the stack as written but not yet run.
- Not verified: building the images, starting the stack, the first DAG run in containers. Possible snags to watch for in that first run: dbt writing anything into the read-only project folder, and RustFS volume permissions (it runs as uid 10001; a named volume should be fine).
- Evidence: bare `pytest` → `273 passed, 1 skipped, 1 warning`; `ruff check .` → `All checks passed!`.

### 2026-12-03 · T1.1 · the stack runs: first live `docker compose up` and a backfill in containers (done)

User installed Docker Desktop (4.101.0; Docker 29.10.1, Compose v5.8.1) and ran `scripts/make_env.py` to create `.env`.
- `scripts/make_env.py` (new, test-first, `tests/test_make_env.py`, 12 tests, red first: script missing): copies `.env.example` to `.env`, fills the 7 Compose secrets with random URL-safe values (Fernet key validated), never prints them, never overwrites an existing `.env`, and comments out the example's placeholder `DATABASE_URL`. Red-green: disabling the overwrite guard failed its test.
- `docker compose ... config --quiet` → exit 0. Build: both images built. **Bug 1, `.dockerignore`:** it listed `venv/` but not `.venv/`, and not `private/`, `lake/`, `warehouse/` or `ml/artifacts/`, so `COPY . .` put the 1.2 GB Windows venv in the app image (283 MB+ context, a 174 s `chown`). On the other machine it would also have copied `private/` (resumes, job posting) into the image the deploy builds. Fixed with a parametrized test (5 red first); after the fix the app's `/app` is 980 KB and a rebuild took 9 s. `src/` stays excluded (the app doesn't import `puckiq`).
- `up -d`: databases and RustFS healthy, `lake-bucket` → `lake bucket ready: puckiq-lake` (exit 0), `airflow-init` → `Database migration done!` (exit 0). **Bug 2, app crash loop (7 restarts):** `ModuleNotFoundError: No module named 'psycopg'` from `database.py:32`. Control in the image: SQLAlchemy 2.1.9 maps `postgresql://` to `psycopg` (3), and only `psycopg2` was installed; `postgresql+psycopg2://` created an engine. The Airflow image wasn't affected (Airflow holds SQLAlchemy at 2.0.55 and has both drivers). A fresh prod install would crash the same way. Fix: `psycopg[binary]>=3.1` in `requirements.txt`, test-first (`test_db_driver.py`, red on the same error locally).
- Health after the fix: all 7 long-running services healthy, app restarts 0. `GET :8080/api/v2/monitor/health` → 200 (metadatabase and scheduler healthy), `GET :8001/health` → 200 (`model_predictions: 0`), `GET :9000/health` → 200 (RustFS 1.0.7). `airflow dags list-import-errors` → none; both DAGs listed.
- **Backfill in containers:** unpaused `puckiq_backfill` only, triggered with season 20252026 → run `success` in 19 min 51 s: land_season 15 min 13 s (1,312 games into RustFS over S3), load_warehouse 1 min 28 s (DuckDB `httpfs` from RustFS), dbt_build 2 min 35 s (dbt's output went only to the data volume, so the read-only repo mount works), data_quality 20 s. Warehouse in the volume: 1,312 games, 2,624 team-games, 112,091 shot attempts, 1,063 players, 35 teams; 1,312 manifest entries; DQ all 6 checks `pass`.
- **Bug 3, tests read the developer's `.env`:** with `.env` present and the stack's Postgres on 5432, `test_live_scores_api.py::test_app_lifecycle_starts_and_stops_background_jobs` and `test_rate_limit.py::test_the_app_limits_analyze` failed (`password authentication failed for user "skateiq_user"`) and the suite took 8 min of connection timeouts. Control: with `.env` set aside both passed. Fix: root `conftest.py` pins `DATABASE_URL` to the app's own SQLite default before the app is imported (load_dotenv never overrides a set variable); the placeholder line in the user's `.env` was commented out (it held no secret; nothing printed).
- Found, not fixed: the app's UI still says "Get AI Prediction" and shows a not-yet-predicted game as a red "Prediction Error". The data behind it is right (no predictions in the stack's app DB).
- Evidence: bare `pytest` → `293 passed, 1 skipped, 1 warning` (85 s, with `.env` present and Postgres on 5432); `ruff check .` → `All checks passed!`.

### 2026-12-03 · T3.5 · sqlfluff and `dbt parse` in CI

User: "T3.5 sqlfluff in CI".
- `dbt/puckiq/.sqlfluff`: DuckDB dialect, jinja templater with sqlfluff's dbt built-ins and the project's macros (the dbt templater compiles through the adapter, so it's avoided to keep CI credential-free), 120-character lines, lower-case keywords. Four rules are off, each with its reason in the file, because following them changes what a model returns: ST06 (reorders mart columns), ST07 (`using` → `on`; DuckDB's `using` merges the key column, so `select *` output changes), AM04 (deliberate `select s.*`), RF04 (renaming the `zone` column breaks the data contract).
- Starting point: 215 violations in 12 files (136 spacing, 31 indentation, 14 implicit table aliases, …). `sqlfluff fix` fixed 209; three were fixed by hand: aliases on the second branch of `fct_team_games`'s `union all` (DuckDB already names union columns from the first branch) and a qualified `prev.source_loaded_at` in `fct_shot_attempts`'s incremental filter.
- **No behavior change, shown with data:** a scratch script built the dbt project on the test fixtures before and after the fix and fingerprinted every relation (columns and types in order, row count, SHA-256 of the sorted rows): identical, 12 relations, 1,866 rows, 49 dbt nodes passing. The first comparison differed in `stg_games` and `fct_shot_attempts`. Control: two builds of the *same* code differed in exactly those two, and both carry the per-build load timestamp (`loaded_at` / `source_loaded_at`), so those two columns are excluded from the hash. The incremental path is covered by the existing slow test `test_incremental_rebuild_replaces_a_corrected_game_completely`, which passes.
- Tests (`tests/test_sql_lint.py`, 2): sqlfluff is clean on models, tests and macros (at least 13 files found); `dbt parse` succeeds with `PUCKIQ_WAREHOUSE` pointing at a missing folder, writes a manifest, and creates no warehouse. Red-green: the original `fct_team_games.sql` failed the lint test (LT09, LT02, …), and the fixed file passed. A broken `ref('fct_gamez')` failed the parse test ("depends on a node named 'fct_gamez' which was not found"), and the fixed ref passed.
- CI (`.github/workflows/ci.yml`): new steps `sqlfluff lint models tests macros` and `dbt parse --profiles-dir .` in `dbt/puckiq`, with `PUCKIQ_WAREHOUSE` pointing nowhere; no secrets. `deploy.yml` untouched. `sqlfluff>=4.5,<5` added to `requirements.txt` (4.5.0 locally).
- GitHub Actions (after the user's OK and push of `c642865`): run 47162822127 green in 3m8s. ruff `All checks passed!`, sqlfluff `All Finished!`, `dbt parse` OK, pytest `262 passed, 1 skipped, 1 warning` on Python 3.11. Annotation: `actions/checkout@v4` and `actions/setup-python@v5` target the deprecated Node.js 20 (still runs; bump when convenient).
- Evidence: bare `pytest` → `262 passed, 1 skipped, 1 warning`; `ruff check .` → `All checks passed!`.

### 2026-12-03 · T0.5 · rename SkateIQ to PuckIQ

User: "read plan.md and pick up from the handoff" (second device).
- Test-first (`tests/test_rename.py`, 6 tests, all red first for the expected reason): no "SkateIQ" in tracked files outside an allowlist; `APP_NAME` default is PuckIQ in `config.py` and `.env.example`; `exceptions.PuckIQException` is the base class (no `SkateIQException` left); both HTML page titles start with PuckIQ; no link to `A71as/PuckIQ`, a repo that doesn't exist yet.
- Renamed: `APP_NAME`, module docstrings, page titles and headings (`nhl_html`, `analytics_html`, `test_live_scores.html`), the old User-Agent `SkateIQ/3.0.0` to `PuckIQ/0.1` (matching `USER_AGENT`), the logger `skateiq.requests` to `puckiq.requests`, the exception base class, the example log file, and the local `docker-compose.yml` container names.
- Kept on purpose (allowlisted in the test, with reasons): the GitHub URL (repo rename is in the Human queue), `skateiq.db` (existing local SQLite file), the Postgres db/user `skateiq`/`skateiq_user` (renaming orphans existing volumes), and the deploy files `deploy.yml`, `deploy.sh`, `deploy-webhook.sh`, `docker-compose.prod.yml`, `render.yaml` (no deploy changes without the user's OK; they also hold the server path `/opt/skateiq`, the webhook `deploy-skateiq` and the Docker Hub image `aoa29/skateiq`). Docs already labeled "SkateIQ era" stay as history.
- Red-green: a blanket replace also rewrote the User-Agent's GitHub URL to `A71as/PuckIQ`, a dead link. Caught on diff review, so I reverted it and added the link test; putting the bad URL back failed that test (`1 failed, 5 passed`), and restoring it passed (`6 passed`).
- Finding (not fixed, pre-existing): `config.py` can't be imported on pydantic v2 (`PydanticImportError: BaseSettings has been moved to the pydantic-settings package`). Nothing imports it, so the app is unaffected; the test reads its source instead. Fix or delete it when the settings get consolidated.
- Evidence: bare `pytest` → `260 passed, 1 skipped, 1 warning`; `ruff check .` → `All checks passed!`.

### 2026-12-03 · T6.3 · resume updated from metrics.md (source only; PDF pending)

User: "Update the resume based on the roadmaps completion".
- `private/resume.tex` (excluded from git; backup `private/resume_2026-12-02_before_puckiq.tex/.pdf`): the two old PuckIQ bullets (GPT-4o, MoneyPuck, a 37-test suite, a Digital Ocean deploy) are replaced by four bullets on the pipeline, dbt, Airflow + data quality, and the models. The heading becomes Python, SQL, Airflow, dbt, DuckDB, XGBoost, FastAPI. Skills gain Airflow, dbt, DuckDB, scikit-learn, XGBoost and dbt tests.
- Every claim traced: 24,880 games / 21 seasons / 1,696,129 shot attempts, xG log loss 0.218 vs 0.249 baseline, 254 tests (`metrics.md`); 11 dbt models and 37 dbt tests (`dbt ls`); 6 DQ checks (`quality.py`); 4,001 players and the 34 s reload (Log, 2026-12-03); GPU XGBoost (Log, GPU challengers).
- Deliberately not claimed: Snowflake (T6.4), a real AWS bucket (T1.2; wording is "S3-compatible lake", tested against a mock), dbt models as separate Airflow tasks, Slack, a public deployment (T0.9), and the win model's 53.5 % accuracy (kept off the page; it's only slightly above the 52.2 % home-team baseline). The Discord alert is code plus tests; a live alert waits for the webhook (T4.3).
- Not verified: one-page fit. Installing a LaTeX engine (Tectonic via Scoop) was blocked by the permission classifier, so the PDF still shows the old version.

### 2026-12-03 · T3.2 · player identity

User: "continue to T3.2". Scope decision: MoneyPuck isn't landed yet (T2.4 open), so this task resolves identity in the NHL data the pipeline has. The MoneyPuck id check moved to T2.4.
- Profiled first: `rosterSpots` exists in all 24,880 games (40 per game, 2005-06 on), 4,001 distinct player ids, every shooter (1,696,129) and goalie (1,686,610) id in `fct_shot_attempts` is in that game's roster, 4 players have two spellings (accents, Max/Maxwell), 159 changed position, and no roster team is outside its game.
- Models, test-first (slow dbt test, red: `dim_players` missing): `stg_roster_spots` (one row per player per game), `int_player_games` (+ season, date, team abbreviation), `dim_players` (one row per NHL player id; name, position and team from the most recent game; games, seasons, teams, name variants, career span), `fct_player_team_seasons` (a traded player gets one row per team), and macro `normalize_name` (lower case, accents removed including ø/ł/ß/æ, which DuckDB's `strip_accents` leaves alone; periods and apostrophes dropped; other separators to one space). New dbt tests: unique player id, accepted position codes and groups, unique player-team-season, and shooter/goalie/player-team-season ids related to `dim_players`.
- Real-data finding: 13 normalized names belong to two different players (the two Sebastian Ahos; two goalies named Matt Murray, both active 2022-26; Elias Pettersson F and D). A name isn't an identity, so `dim_players.name_is_ambiguous` flags them (test-first, red: column missing) and the glossary says name matches need position, team or season too.
- Red-green: ordering oldest-first failed the "latest spelling wins" assertion; removing the ø mapping produced `skar back oneil jr` and failed; restored → passed.
- Real `dbt build`: PASS=49 ERROR=0 in 134 s, so every one of 1.7M shooter and goalie ids resolves. 4,001 players (2,311 F, 1,179 D, 511 G), 995,071 roster spots, 22,776 player-team-seasons, 1,632 in-season regular-season trades, 26 players flagged ambiguous across 13 names. Most games: Ovechkin 1,553 over 21 seasons for one team. Data dictionary regenerated (0 undocumented); GLOSSARY gains Player, Normalized name, Position group.
- Evidence: bare `pytest` → `254 passed, 1 skipped`; `ruff check .` clean.

### 2026-12-03 · app database upgraded in place on startup (fixes `/api/accuracy` 500)

User: "fix db then continue to T3.2".
- Cause: the app never created or upgraded tables at startup (only `python database.py` did), and `create_all` never adds columns to an existing table. The local `skateiq.db` lacked 8 `accuracy_stats` columns from original commit 803de75, and also `users.is_admin`, added this session (T0.2b). So login and admin checks would also have failed on any older database, including an old server database.
- Fix, test-first (`test_db_schema.py`, 5 tests, red: no `upgrade_schema`, then no `init_db` call at startup): `database.upgrade_schema()` creates missing tables and adds missing columns with the model's scalar default (`DEFAULT … NOT NULL` for required ones), so existing rows stay valid; it refuses a required column with no default instead of guessing. It's idempotent and uses the same SQL on SQLite and Postgres. `init_db()` runs it, and the app's startup (`lifespan`) now calls `init_db()`.
- Real run (backup `skateiq.pre-upgrade.db`, gitignored): added `users.is_admin` and 8 `accuracy_stats` columns; a second run added nothing; `GET /api/accuracy` on the running app → 200 (was 500).
- Evidence: bare `pytest` → `253 passed, 1 skipped`; `ruff check .` clean.

### 2026-12-03 · T0.2i · per-client rate limits on the public routes

User: "Yes, start T0.2i". `/api/analyze` no longer calls an LLM (T5.4), but it's public, and the planned Haiku previews (T5.5) will cost per call. Login and register also needed protection against password guessing and spam.
- The old unused `RateLimitMiddleware` trusted `X-Forwarded-For` from anyone, so rotating fake addresses bypassed it, and its client table had no bound. Rewritten test-first (`test_rate_limit.py`, 7 tests, red on the missing `Rule`): a `Rule` per route group with its own token bucket per client (`/api/analyze` 30/min burst 20, so a full 16-game slate fits; login/register 10/min burst 5; env-configurable), a 429 with `Retry-After` and a `detail` message the front end already displays, an LRU-capped client table (10k), and a monotonic clock. Other routes are not limited. Wired into the app inside CORS, so 429 responses keep CORS headers.
- **Found by the real-server check, not the unit tests:** uvicorn 0.55 already rewrites the client address from `X-Forwarded-For` for connections from 127.0.0.1 (`proxy_headers` is on by default), so the middleware's own header handling was redundant and its docstring misleading. Now uvicorn is the single mechanism: the middleware uses `request.client.host`, and `uvicorn.run` sets `proxy_headers=True, forwarded_allow_ips=FORWARDED_ALLOW_IPS` (default `127.0.0.1,::1`, nginx on the same host). The proxy test runs through uvicorn's `ProxyHeadersMiddleware`.
- Red-green: trusting the header directly failed the spoofing and proxy tests; disabling eviction failed the bounded-table test; restored → 7 passed.
- Real server (`python nhl_daily_predictions.py`): 22 rapid analyze calls → 200, the next → 429 with `Retry-After: 1` and a readable `detail`. As a direct client (`FORWARDED_ALLOW_IPS` set to another address), 30 requests with 30 different fake `X-Forwarded-For` values → 22 allowed, 8 × 429 (the header is ignored). Behind a simulated nginx (default setting), client A was limited after 22 calls while client B still got through, and A with a forged left-hand entry was still limited.
- Deployment note (runbook + `.env.example`): in Docker behind the host's nginx, set `FORWARDED_ALLOW_IPS` to the bridge gateway, or all users share one budget.
- Finding (pre-existing, not fixed here): the local `skateiq.db` predates column `accuracy_stats.high_confidence_total` (added in original commit 803de75), so `/api/accuracy` returns 500 locally; `create_all` doesn't add columns. A fresh server DB is unaffected. Fix: a small migration, or recreate the local DB.
- Evidence: bare `pytest` → `248 passed, 1 skipped`; `ruff check .` clean.

### 2026-12-03 · T6.1 docs, a rebuild that keeps the forward test, S3 lake tested against a mock

- **Data dictionary**, test-first (`tests/test_docs.py`, 5 tests, red on the missing module, then the repo test red on 16+ blank descriptions). Descriptions live only in the dbt YAML: every staging, intermediate and mart column described (new `intermediate.yml`, `seeds/seeds.yml`), and the tables Python writes (`shot_xg`, `team_game_xg`, `forward_predictions`, `ml_metrics`, `dq_results`, `raw.load_manifest`) declared as dbt sources so `dbt docs` covers them too. `python -m puckiq.docs --strict` renders `docs/data_dictionary.md` from the warehouse's real columns and types (15 tables, 0 undocumented). New slow test `test_every_built_column_is_documented` runs a real dbt build; red-green proven (blanking `fct_games.venue`'s description failed it, restoring passed). `dbt docs generate` on the real warehouse: 7 models, 7 sources, 1 seed, 25 tests, catalog written.
- **Architecture** (`docs/architecture.md`): mermaid flow, the 7 DAG tasks with what each writes, design choices linked to the ADRs. **Runbook** (`docs/runbook.md`): settings table, health queries, per-task failure table, per-check DQ table, backfill, rebuild, retrain, regenerate docs. Its claims were checked against the code (retries in `fetch_json`, validation before the lake write, backfill DAG chain).
- **Gap found while writing the runbook:** `warehouse rebuild` deleted the DuckDB file, including `marts.forward_predictions` (the live forward test, which can't be regenerated). Fixed test-first (3 tests, red: `ImportError`, then a failed rebuild lost the predictions): `warehouse.rebuild()` moves the old file aside, loads the new one, copies `forward_predictions` and `ml_metrics` over with `ATTACH`, and only then deletes the old file; on any failure the old warehouse is put back unchanged.
- **Real rebuild** (runbook procedure, backup at `warehouse/puckiq.pre-rebuild.duckdb`): `rebuild` 24,880 games in 33.9 s, kept 16 forward predictions + 39 metric rows → `dbt build` PASS=33 ERROR=0 (107 s) → out-of-fold scoring on GPU 21 s → quality exit 0 → docs 0 undocumented. Counts identical to before (16 / 39 / 1,686,390 scored shots / 1,696,129 attempts); total xG 110,976 → 110,997 (+0.02 %, GPU XGBoost is not bit-for-bit deterministic).
- **S3 lake**, test-first (`tests/test_s3.py`, red: requests went to real AWS with the fake test keys and were rejected): `PUCKIQ_S3_ENDPOINT` routes s3fs to MinIO or a mock; `Warehouse` on an S3 lake loads `httpfs` and creates a session-only DuckDB secret (env keys, else the AWS credential chain). Against a local moto server: lake round trip (ETag fingerprint), backfill lands 2 games, warehouse loads both over httpfs, and the reload skips both. `s3fs` and `moto[server]` added to `requirements.txt`; pipeline variables added to `.env.example`. A real bucket still needs T1.2.
- Evidence: bare `pytest` → `241 passed, 1 skipped`; `ruff check .` clean.

### 2026-12-03 · T5.4 · the web app serves the trained model (GPT-4o removed)

User: "start building the next steps of the project" (not the resume).
- Test-first (`test_app_predictions.py`, 6 tests, plus 1 in `tests/test_forward.py` and 1 in `tests/test_pipeline.py`, all red first): the export copies predictions with canonical names and is idempotent; `/api/analyze` serves the model probability matched by game id or by date + team names, with no OpenAI key; 404 with a clear message when there's no prediction; records a `Prediction` for accuracy tracking; OpenAI is gone from the app and requirements.
- Forward predictions now store their model inputs (`features` JSON). New app table `model_predictions` (`database.ModelPrediction`); `pipeline.export_predictions()` copies `marts.forward_predictions` into it; the daily DAG has a new last task, `export_predictions`.
- `/api/analyze` rewritten: returns home/away %, a 1-10 confidence from the distance to 50/50, `source: "puckiq-model"`, `model_version`, and a plain-language explanation (Elo edge, xG for/against over the last 20 games, rest/back-to-backs, home ice). `MatchupAnalyzer` keeps only the narrative prompt builder (plumbing for the Haiku previews, T5.5). The OpenAI client, GPT-4o call, regex probability parsing and `openai` requirement are removed. `/health` reports the model prediction count. Front end sends the real NHL id when `game_id` is missing.
- Daily `score_shots` is now out-of-fold (`pipeline.score` → `score_out_of_fold` with the recipe from the saved xG metrics; XGBoost device from `PUCKIQ_XGB_DEVICE`, default cpu). This keeps the audit's leak fix in the scheduled pipeline.
- Real run: `forecast(2026-12-04)` → 4 new predictions with inputs; `export_predictions()` → 16 rows in the app DB; `POST /api/analyze` (NYI vs SJS) → 200, NYI 60 % / SJS 40 %, explanation: NYI Elo +58, xG +0.13 for / -0.17 against, both on 3 days' rest; `/health` → `model_predictions: 16`. The 12 predictions locked earlier for 2026-12-03 predate the `features` column, so their explanation has only the home-ice line.
- Evidence: bare `pytest` → `230 passed, 1 skipped`; WSL DAG tests `10 passed`; `ruff check .` clean.

### 2026-12-03 · win-model audit: benchmarks, leak fix, Elo, why 2025-26 scored low

- User asked how good 54.6 % is and to audit against other models. Public reference points (web search): an estimated single-game ceiling of ~62 % (Weissbock, uOttawa thesis; NHL ≈ 24 % skill / 76 % luck), whose models peaked at 59.8 %; betting favorites 58.6 % (2013-14…2019-20, Action Network); "home team always" ~53–55 %.
- Audit (`scripts/winprob_audit.py`, season-forward validation 2016-17…2024-25, never reads 2025-26): the existing model averaged 59.2 % / 0.668 on validation, so 54.6 % on 2025-26 was the outlier.
- Leak fixed, test-first: team xG for 2022-23…2024-25 came from an xG model trained on those same shots. New `score_out_of_fold` scores each season with a model trained only on the 3 seasons before it (the first season uses the 3 after); the test asserts no season scores itself. Real run on the GPU: 17 seasons in 22 s. Re-audit on leak-free xG: current 58.9–59.0 % / 0.669.
- Candidates on validation (log loss / accuracy): +Elo 0.6646 / 59.7 % (best); all features 0.6648 / 59.6 %; EV/special-teams xG with EWMA 0.6677 / 59.0 %; Elo alone 0.6689 / 59.1 %; +goalie GSAx 0.6690 / 59.0 % (no gain: the starter is only identifiable from shots after the fact, so the feature is noisy as built); app formula 0.6811 / 57.7 %; home rate 0.6892 / 54.5 %.
- Elo added to production, test-first (6 tests, red first): pre-game rating gap, margin-of-victory weighted, halved for OT/SO, 70 % carried into a new season, unplayed games get a gap without an update. `load_team_games` now left-joins team xG so 2005-06…2008-09 warm Elo up (training still from 2009-10).
- Final (selected logistic over 3 XGBoost configs; validation mean log loss 0.6573): test 2025-26 accuracy **53.5 %**, log loss **0.687**, vs home 52.2 % / 0.693 and formula 52.9 % / 0.699. Within noise of the previous 54.6 % (SE ≈ ±1.4 pp on 1,312 games); kept because it wins on validation. Elo coefficient 0.33 (largest), xG-against −0.14, xG-for +0.11.
- Why 2025-26 is hard (diagnostics only, no tuning on the test season): lowest home win rate since 2015-16 (52.2 %), highest OT/SO share (24.8 %), tight standings spread (0.080), and Elo alone only 52.9 % vs 55–62 % in every other season. 2026-27 to date: Elo alone 57.2 %.
- Tonight's 12 forward predictions stay locked with the previous model; later predictions use the new model (`model_version` recorded).
- Evidence: bare `pytest` → `222 passed, 1 skipped`; `ruff check .` clean; `metrics.md` regenerated; README results updated with validation, test and context.
- Next levers, untried: tune Elo K/home-ice/carry on validation; model regulation wins separately (OT/SO is close to a coin flip); confirmed starting goalies day-of (needs a pre-game source).

### 2026-12-03 · full history, real model results, green Airflow run (T5.1–T5.3, T4.1, T6.2)

- Backfill finished: 24,880 games, 0 failed attempts. Every season has the expected count (1,230 / 1,271 / 1,312 for 30 / 31 / 32 teams, 720 for 2012-13, 1,082 for 2019-20; 2020-21 skipped), plus 446 games of 2026-27.
- Rebuild: `warehouse rebuild` → `{'loaded': 24880}` in 33.6 s; `dbt build --full-refresh` → `PASS=33 ERROR=0` in 1m48s.
- xG, first attempt (all history 2009-10…2024-25, selection over logistic + 6 XGBoost configs): test 2025-26 log loss 0.2269, AUC 0.736, xG 8,408 vs 7,578 goals (+11 %). The calibration table showed over-prediction only in the top two deciles (0.25 predicted vs 0.17 observed); rebound share drifted from 7.1 % (2021-22) to 10.5 % (2025-26) and wrist/snap labels shifted. A validation-only experiment (folds 2022-23…2024-25, no test data) favored recent training windows (3-season mean val log loss 0.21915 vs 0.22413 all history); isotonic recalibration fixed totals but lost log loss. → D19.
- xG, final (selection over 21 candidates = models × windows {3, 5, all}): `xgb_d3_lr0.05_n600_w3`, trained 2022-23…2024-25 (338,714 shots). Test 2025-26 (111,099 shots): log loss **0.2181** vs baseline 0.2490, AUC **0.766**, Brier 0.0590, xG 7,904 vs 7,578 goals (**+4.3 %**). Training took 1m51s on the GPU.
- Scoring: 1,686,609 shots → `marts.shot_xg` / `marts.team_game_xg` in 3 s.
- Win model (selection over logistic + 3 XGBoost configs → logistic), trained 2009-10…2024-25 (18,201 games), test 2025-26 (1,312 games): log loss **0.685** vs "home at training rate" 0.693 and the app's formula 0.699; accuracy **54.6 %** vs 52.2 % (2025-26 home win rate) and 52.9 % (formula); AUC 0.569. Coefficients: xG-for difference +0.18, xG-against difference −0.20, home back-to-back −0.10. Caveat: team xG for 2022-23…2024-25 is in-sample for the xG model (training features only; the test season is out of sample).
- Forward test: 12 predictions recorded for 2026-12-03 (e.g. CAR 0.785 vs CBJ; OTT 0.489 vs NJD).
- WSL: lake (2.5 GB, 24,880 files) and warehouse copied to ext4 (`~/puckiq-data`) in 89 s; `scripts/airflow_wsl.sh` (sync/test/standalone). Full `airflow dags test puckiq_daily` → **state=success**: land 1 new, load 1/24,880 skipped, dbt 33/33, data quality, score_shots (first try failed: `ModuleNotFoundError: xgboost` in the Airflow venv; installed; the retry passed), forecast 0 new (locked predictions kept). New DAG-env test asserts xgboost/sklearn/joblib/duckdb/fsspec import (WSL: `10 passed`).
- `metrics.md` generated: 24,880 games, 1,696,129 shot attempts, 6/6 DQ checks passing, both models (with model type, window, how selected), 216 tests.
- README rewritten around the built pipeline and the measured results; the roadmap separates built from next.

### 2026-12-03 · GPU challengers and season-forward model selection (code done)

- XGBoost 3.4.1 (CUDA build) on the RTX 4080 Super: 1M rows × 20 features, 300 trees, depth 6 → GPU 1.2 s vs CPU 2.6 s.
- `puckiq.ml.select`: `season_forward_folds` (each of the last N training seasons validated on a model trained on the seasons before it) and `select_model` (lowest mean validation log loss wins). The test season is never passed in.
- xG: candidates are the spline logistic model plus an XGBoost grid (depth 3/5/7 × learning rate 0.05/0.1, GPU); `select_and_evaluate` refits the winner on all training seasons and tests once; `cv.csv` saved. CLI `python -m puckiq.ml.xg --select --device cuda`.
- Win model: logistic plus three small XGBoost configs (CPU; ~18k games), same selection; CLI `--select`.
- Test-first (red: missing `puckiq.ml.select`, `xgb_factory`, `select_and_evaluate`): 5 new tests on synthetic data, including that the test season never appears in the CV table. Tests use `device="cpu"` so CI runs without a GPU.
- Evidence: bare `pytest` → `214 passed, 1 skipped in 29.12s`; `ruff check .` clean. `scikit-learn`, `xgboost`, `joblib` added to `requirements.txt`.

### 2026-12-03 · using the hardware (user approved items 1–3 and WSL)

- Machine: AMD Ryzen 7 9800X3D (8 cores / 16 threads), 31 GB RAM, NVIDIA RTX 4080 Super (16 GB, driver 610.88), Samsung 990 Pro NVMe.
- WSL: `C:\Users\Atlas\.wslconfig` → `memory=24GB`, `processors=16`; after `wsl --shutdown`, WSL reports 16 threads and 23 GB.
- DuckDB memory default 8 GB → 20 GB (`tune()` and the dbt profile; still `PUCKIQ_DUCKDB_MEMORY`).
- Parallel batch loading, test-first (red: `unexpected keyword argument 'batch_size'`, and a broken file left 0 rows instead of committing the first batch): fingerprints in a thread pool, changed files loaded in batches of 500 with `read_text` over the batch's file list (DuckDB reads them in parallel), rows + manifest committed per batch. A bad file rolls back only its batch; the next run resumes. Benchmark: full rebuild of 22,887 files in 29.9 s (the one-at-a-time loader managed 2,734 files in 41 s, about 5.7 min at this size): ~11× faster. Warehouse file 0.24 GB.
- Evidence: bare `pytest` → `209 passed, 1 skipped`; `ruff check .` clean.

### 2026-12-03 · real-data dbt build green; quality checks on the real warehouse

- Windows: `python -m puckiq.warehouse load` → `{'loaded': 2734, 'skipped': 16006}` in 41 s; `dbt build` → `PASS=33 WARN=0 ERROR=0` in 1m26s on 18,740 real games. That includes `assert_goals_match_final_score` across every game (shootouts too) and the team relationships with ATL/PHX.
- Quality checks on the real warehouse: freshness, duplicates, games without plays, required keys all pass; `shot_missing_coordinates` 103 of 1,167,595 attempts (0.01 %, seasons from 2009-10); `schema_new_keys` warned on `specialEvent` (outdoor/showcase games), now a known key.
- The coordinate check over the whole warehouse ran out of memory at 8 GB, and season by season took more than 10 minutes. It now covers the latest load only (games loaded within a day of the newest load), which is what a daily monitor needs; history is settled by D18. Real run: 15 s.
- Bug found on real data, test-first: freshness reported 5.2 h right after a load, because `loaded_at` was stored in local time (EST) and compared against UTC. `tune()` now sets the DuckDB session `TimeZone = 'UTC'`. Rows loaded before the fix are 5 h off until the warehouse is rebuilt.
- dbt deprecation fixed: the custom unique-combination test takes its columns under `arguments:`. `dbt parse` is clean.
- Evidence: bare `pytest` → `207 passed, 1 skipped in 34.34s`, 0 warnings; `ruff check .` clean.

### 2026-12-03 · first full Airflow run: real-data failures found and fixed

- `airflow dags test puckiq_daily` in WSL (Airflow 3.4.0): land → `{'landed': 431, 'skipped': 15, 'not_final': 25}` (2026-27 caught up to today); load_warehouse → `{'loaded': 15991, 'skipped': 15}` in ~10 min; dbt_build → `PASS=26 ERROR=3 SKIP=4`, retried once, same result, run failed (exit 1). The orchestration behaved as designed: retry, then fail, with the failure callback logging that no webhook is set.
- Failures, all real data the fixtures didn't cover: (1) `fct_shot_attempts`: `Could not convert string '' to INT32`, because `situationCode` is empty in pre-2009-10 data; (2) and (3) `relationships fct_games.home/away_abbrev → dim_teams`: 598 games each, with `PHX` (2005-06 to 2013-14) and `ATL` (Atlanta Thrashers, 2005-06 to 2010-11) missing from the team registry.
- A diagnostic query that unnested every play across 16k games ran out of memory at 25 GB. New `warehouse.tune()` sets `memory_limit` (env `PUCKIQ_DUCKDB_MEMORY`, default 8GB) and `preserve_insertion_order=false` on every pipeline connection, and dbt's profile sets the same.
- Coverage by season (10 % sample) → D18: xG data starts 2009-10.
- Fixes, test-first (7 new cases red first): `teams.py` adds `PHX` Phoenix Coyotes and `ATL` Atlanta Thrashers as historical (35 teams, seed regenerated; "Coyotes" still means ARI, "Jets" WPG); `int_shot_attempts` uses `try_cast(nullif(...))` for situation digits, strength `unknown` and empty net false when missing (dbt test with an ATL/PHX game, empty codes and no defending side); `shot_missing_coordinates` only counts seasons from 2009-10.
- Evidence: bare `pytest` → `206 passed, 1 skipped in 39.34s`, 0 warnings; `ruff check .` clean. Re-run of the DAG after the backfill finishes.

### 2026-12-03 · T5.2, T6.2 tooling, forward test, DAG model steps (code done; real runs pending)

- T5.2 `puckiq.ml.score.score_shots` (test-first, 3 tests): scores every non-empty-net attempt into `marts.shot_xg` and totals `marts.team_game_xg` (two mirrored rows per game); re-running replaces both tables.
- Found while planning the DAG run: atomic writes leave `….json.tmp-<id>` files in the same folder, and `Lake.list` returned them, so a load running during the backfill could read a half-written file. Test-first (listing included the temp file), fixed: listing skips in-flight temp files.
- T6.2 `python -m puckiq.metrics` writes `metrics.md` from measured numbers only (games and shot attempts by season, latest DQ run, model metrics, test count; missing numbers are written as "not measured yet"). Its 2 tests were written after the code; sabotaging the game count and the DQ table made them fail, so they can catch errors.
- Forward test (D17) `puckiq.ml.forward` (test-first, 4 tests): `predict_upcoming` builds the same leak-free features for unplayed games, `record_predictions` keeps the first prediction per game (red-green: without the guard, a second run hit a primary-key violation), `forward_scorecard` scores predictions against final results. DuckDB 2.0 note: `fetchone()` leaves a result open and blocks `register()`; this module uses `fetchall()`.
- `NHLClient.upcoming_games(date)` and `pipeline.score()` / `pipeline.forecast()` (both skip cleanly until a model is trained). The daily DAG is now land → load_warehouse → dbt_build → data_quality → score_shots → forecast. WSL: `16 passed` for the DAG and pipeline tests (scikit-learn added to the Airflow venv).
- Also: pandas `join(lsuffix, rsuffix)` deprecation → `suffixes`; suite back to 0 warnings.

### 2026-12-02 · T5.3 code · win-probability model (tests green; real training pending)

- `puckiq.ml.winprob`: leak-free pre-game team features (shifted rolling xG for/against and goal diff over 20 games, season points %, last-10 win rate, rest days, back-to-backs, games played), home-minus-away logistic regression, evaluated on a held-out season against "home wins at the training rate" and the app's formula. `heuristic_home_prob` is checked against the app's `heuristic_probabilities` by a test. Test-first, 7 tests: red `ModuleNotFoundError`, then one test fix (sort ties by game id like the code). `7 passed`.
- Next (T5.2): score every shot with the xG model into `marts.team_game_xg` (needed by `load_team_games`), then train both models on the real backfill with the D17 split.

### 2026-12-02 · history backfill command, atomic lake writes, xG trainer (in progress)

- User decision (2026-12-02): 2026-27 is not part of the history pull, since it's the season to test against; the daily DAG lands it as games finish. Split confirmed as D17: train 2005-06…2024-25 minus 2020-21, held-out test 2025-26, 2026-27 as a live forward test.
- `python -m puckiq.ingest history` (defaults `--first 20052006 --last 20252026 --skip 20202021`; keeps the shortened 2012-13 and 2019-20 per D13), resumable. Test-first: `history_seasons` (20 seasons). Started in the background at 20:38, logging to `logs/backfill_history.log`; progress with `powershell -File scripts\backfill_progress.ps1`.
- Lake writes are now atomic locally (temp file + `os.replace`). Test-first: a simulated crash mid-write left a truncated file under the real key (`assert not True`); now it doesn't. The old four-season job was stopped before switching; a scan of every landed file found 0 partial or non-final files (2023-24: 1,312, 2024-25: 175, 2026-27: 15 kept).
- `puckiq.ml.xg` (T5.1 code): logistic regression on spline-encoded distance and angle, shot type, strength state, rebounds and time since the previous event; empty-net shots excluded; train on earlier seasons, evaluate on a held-out season (refuses overlap); log loss vs a league-average baseline, Brier, AUC, xG vs goals, calibration deciles, by strength state; saves metrics.json, calibration.csv, by_strength.csv, model.pkl and `marts.ml_metrics`. Test-first on synthetic shots with a known truth: `7 passed`. The real training run waits for the backfill.

### 2026-12-02 · T4.1, T4.4 · Airflow DAGs (done; full run pending)

- WSL Ubuntu (Python 3.12.3) per D16: `~/puckiq-venv` with Apache Airflow 3.4.0, installed against the official constraints file for 3.12; `~/dbt-venv` with dbt-duckdb (kept separate so dbt's dependencies can't break Airflow's).
- `puckiq.pipeline` (tested without Airflow, `tests/test_pipeline.py`, 9 tests, red first: `ModuleNotFoundError`): `current_season()` (September onward is the new season; the offseason keeps the season that ended), `land()` (resumable season backfill), `load()`, `dbt_build()` (`dbt build`, raises on any failed model or test), `quality()` (records results, alerts, raises `DataQualityFailed`), `notify_failure()` (Airflow `on_failure_callback` → Discord with DAG, task, try, error, log URL). Paths come from `PUCKIQ_LAKE_URL`, `PUCKIQ_WAREHOUSE`, `PUCKIQ_DBT`, `DISCORD_WEBHOOK_URL`.
- `dags/puckiq_daily.py` (10:00 UTC, catchup off, one active run because DuckDB has one writer, 1 retry, failure callback): land → load_warehouse → dbt_build → data_quality. `dags/puckiq_backfill.py` (manual, `season` param validated `^\d{8}$`): the same chain for one season. Both import on Airflow 3 (`airflow.sdk`) or 2.
- `tests/test_dags.py` (skipped where Airflow isn't installed): no import errors, task order, one active run, season param, the failure callback on every task. Two fixes for Airflow 3.4: `DagBag` no longer takes `include_examples`, and `get_dag` reads the metadata DB, so the tests use `dagbag.dags[...]`.
- Evidence: in WSL, `pytest tests -k "not dbt"` → `46 passed` (also the first Python 3.12 run of the pipeline code); on Windows, bare `pytest` → `169 passed, 1 skipped` (the DAG tests skip without Airflow); `ruff check .` clean.
- Not done here: astronomer-cosmos (dbt models as separate Airflow tasks); `dbt build` runs as one task for now. A full `airflow dags test puckiq_daily` waits until the background backfill stops writing to the lake.

### 2026-12-02 · T4.2 (+ T4.3 alert code) · data-quality checks and Discord alert (done)

Test-first: `tests/test_quality.py` (12 tests) on a throwaway warehouse loaded from real payloads. RED: `ModuleNotFoundError: puckiq.quality`.

- `puckiq.quality.run_checks` → `raw_freshness` (hours since last load; warn > 36 h, fail > 96 h), `duplicate_games`, `games_without_plays`, `schema_required_keys` (fail if a payload lacks id/season/gameType/gameDate/gameState/homeTeam/awayTeam/plays), `schema_new_keys` (warn on top-level keys the NHL added), `shot_missing_coordinates` (share of unblocked attempts without x/y; warn > 2 %, fail > 10 %). `write_results` appends to `marts.dq_results` with a run id. `alert` posts the failed checks to `DISCORD_WEBHOOK_URL` (nothing sent when all pass or no webhook is set). CLI `python -m puckiq.quality` exits 1 on any failure.
- Bugs found while going green: DuckDB parses `play->'$.x' is null` as `play->('$.x' is null)` (parenthesized); logging `extra` with a `name` key collides with `LogRecord.name` and raised `KeyError`, but only when INFO logging was on. The CLI test now sets INFO itself and asserts the per-check log record. Red-green: restoring the colliding `extra` → that test fails on its own; restored → `12 passed`.
- Evidence: bare `pytest` → `160 passed in 22.10s`, 0 warnings; `ruff check .` clean.
- Still open for T4.3: the Airflow failure callback (with the DAG) and the live forced-failure check, which needs the user's Discord webhook URL.

### 2026-12-02 · T3.1, T3.3, T3.4 · dbt on DuckDB (done)

- Project `dbt/puckiq` (dbt-core 1.12.8, dbt-duckdb 1.11.1, one thread because DuckDB has one writer). Source `raw.play_by_play` with unique/not-null tests and freshness on `loaded_at`. Staging: `stg_games` (typed game row) and `stg_plays` (one row per event, clock → seconds). Intermediate: `int_shot_attempts`, unblocked attempts outside shootouts with the shooter's perspective: coordinates normalized to attack x = +89 (from `homeTeamDefendingSide`, or the shot's side for older games), distance, angle, strength state and empty net from `situationCode`, rebound (same team, ≤ 3 s, same period). Marts: `fct_games`, `fct_team_games` (two rows per game), `fct_shot_attempts` (incremental), `dim_teams` (from a seed generated from `teams.py`, 33 rows).
- Tests: unique/not_null, relationships (plays → games, shots → games, games → teams), accepted_values (outcome, winner, event type), a dependency-free unique-combination test, and a custom singular test `assert_goals_match_final_score` (play-by-play goals add up to the final score, counting a shootout win as one goal).
- `tests/test_dbt.py` runs real `dbt build` through dbt's Python API on a throwaway warehouse loaded from real payloads. These were written alongside the SQL, not strictly first; the red cases below are the proof they can fail. Checked: 3 games → 3 `fct_games`, 6 `fct_team_games`, shot attempts and goals equal to counts computed from the JSON, sane coordinates, 33 teams. A final score the play-by-play can't explain fails the build on `assert_goals_match_final_score`.
- Bug caught test-first: the incremental `fct_shot_attempts` first used `unique_key=[game_id, event_id]` and a high-water mark read through `stg_games`. A corrected game kept its removed events (`assert 84 == 11`). Now `unique_key='game_id'` (the whole game is replaced) and the mark is a `source_loaded_at` column stored in the fact table. → `3 passed`.
- Evidence: bare `pytest` → `148 passed in 21.34s`; `ruff check .` clean. `dbt-duckdb` added to `requirements.txt`; dbt build output ignored.
- Open: T3.2 (player identity across NHL API and MoneyPuck) and dbt docs generation (`dbt docs generate`).

### 2026-12-02 · T2.1, T2.3, T1.4, T2.5 · typed client, landing, DuckDB raw loads (done)

Test-first. `tests/` (19 tests) uses one real play-by-play game captured with one request (`tests_fixtures/pbp_2026020437.json`: NJD 5–2 SJS, 320 plays) and a URL-routed fake client. RED: `ModuleNotFoundError` for `puckiq.lake` / `puckiq.nhl`. One test spec fix before green: DuckDB returns `game_date` as a `date`, not the JSON string.

- `puckiq.nhl.NHLClient`: every request through `api_utils.fetch_json` (retry/backoff), at least `min_interval` seconds apart (0.5 s default), pydantic validation of the fields the pipeline relies on (id, season, game type, date, team ids/abbreviations, plays with type and period). The raw payload is returned unchanged; 404 → `GameNotFound`. `season_game_ids("20242025")` → 2024020001, 2024020002, …
- `puckiq.lake.Lake`: fsspec-backed landing zone (local `lake/` now, `s3://…` later), deterministic keys `nhl/play_by_play/season=<season>/game_id=<id>.json`, fingerprints (S3 ETag, or MD5 locally).
- `puckiq.ingest`: `land_game` skips a landed key without a request (resumable), `--force` overwrites the same key, and malformed payloads are never written. `backfill_season` walks game ids, stops after N consecutive missing ids, and journals every attempt (landed/skipped/missing/failed + error) to `_journal/backfill_<season>.jsonl`; a failed game doesn't stop the run. CLI: `python -m puckiq.ingest backfill --season 20242025`.
- `puckiq.warehouse.Warehouse`: DuckDB with `raw`/`staging`/`marts` schemas. `raw.play_by_play` (one row per game, key columns plus the full JSON payload) is loaded by DuckDB itself (`read_text` on the lake URI). `raw.load_manifest` records each file's fingerprint: unchanged files are skipped, a changed file replaces its row in one transaction, and `rebuild` recreates everything from the lake. CLI: `python -m puckiq.warehouse load|rebuild`.
- Boxscores are not landed: play-by-play already carries final scores, teams and shots-on-goal totals (halves the requests). T2.2 (schedule/standings/rosters snapshots) and T2.4 (MoneyPuck files) stay open.
- GREEN: `tests/` → `19 passed`; bare `pytest` → `143 passed in 14.45s`; `ruff check .` clean. `duckdb`, `fsspec` added to `requirements.txt`; `lake/` ignored.
- Red-green proof: disabling the manifest skip and the landed-key skip → `4 failed, 15 passed`; restored → `19 passed`.
- Real run (15 requests): `backfill --season 20262027 --max-games 15` → `{'landed': 15, ...}` in 9.5 s; rerun → `{'landed': 0, 'skipped': 15}` with no requests; `warehouse rebuild` → `{'loaded': 15}`, `load` again → `{'loaded': 0, 'skipped': 15}`. DuckDB over the raw JSON: 15 games (2026-09-29 to 2026-10-01), 102 goals, 700 shots on goal, 390 missed, 457 blocked. Lake 2.0 MB, warehouse 1.3 MB.

### 2026-12-02 · T0.4 (narrowed), T0.6, T0.8 · package, lint + CI, glossary and ADRs (done)

- T0.4 per D16: `pyproject.toml` now has project metadata (`puckiq` 0.1.0, MIT, Python ≥ 3.11), a `src/` package (`src/puckiq/__init__.py`), pytest `pythonpath = [".", "src"]`, and ruff config. The existing app files stay at the root until T4.5.
- Lint: ruff with a conservative base set (`E4, E7, E9, F`). It found 51 issues: 34 autofixed (unused imports, f-strings without placeholders, a redefinition), the rest fixed by hand. SQLAlchemy `== None` / `== True` became `.is_(None)` / `.is_(True)` (not `is`, which would break the SQL). `ConnectionManager.broadcast` had a bare `except` and removed clients from the list while iterating it; it now iterates a copy and catches `Exception`. Also: the unused `used_fallback`, ambiguous `l` names, and a mid-file import moved to the top. `ruff check .` → `All checks passed!`; `ruff>=0.6.0` added to `requirements.txt`.
- T0.6: `.github/workflows/ci.yml` runs `pip install -r requirements.txt`, `ruff check .` and `pytest` on Python 3.11 for pushes to `puckiq-pipeline`/`main` and for pull requests. It is a new file; `deploy.yml` is untouched. Not yet run on GitHub (needs a push, which is the user's call). Python 3.11 is unverified locally (this machine has 3.13, WSL has 3.12); the 3.12 run happens with the WSL Airflow setup.
- T0.8: `GLOSSARY.md` (game, game date, season, team, team abbreviation, canonical name, alias, relocation vs rename, record, last 10, prediction, win probability, narrative, resolution, lock, shot attempt, xG, strength state) and three ADRs in `docs/adr/`: 0001 warehouse separate from the app DB, 0002 DuckDB instead of Snowflake, 0003 team identity by abbreviation. The storage-credentials ADR waits for T1.4, when there is code to explain.
- Evidence: bare `pytest` → `124 passed in 13.77s` (0 warnings); `import puckiq` → `0.1.0`.

### 2026-12-02 · T0.2h, T0.2a, T0.2b · live scores, a real accuracy test, zero warnings (done)

- T0.2h, test-first: `test_live_scores_api.py`. RED: `TypeError: get_live_scores() missing 1 required positional argument: 'date'` and `assert 500 == 200` for `GET /api/live-scores`. Fix: `get_live_scores(date=None)` defaults to today. GREEN: `2 passed`.
- T0.2a: replaced the old `test_accuracy.py`, which caught every exception and returned True/False. It also read `stats.last_7_days_accuracy`, an attribute `AccuracyStats` doesn't have, and couldn't run directly on Windows because it printed characters the console can't encode. New tests assert on a throwaway SQLite DB: 2 resolved predictions (1 correct, high confidence; 1 wrong, low confidence) plus 1 unresolved → total 2, correct 1, 50.0%, confidence buckets right; no resolved → 0. They passed at once, which is correct since they pin working behavior. Red-green proof: sabotaging the correct-count in `update_accuracy_stats` → `1 failed, 1 passed`; restored → `2 passed`. `/api/accuracy` computes its own 7- and 30-day numbers and was not affected.
- T0.2b: first added a lifecycle test with fake updater and scheduler (startup creates and starts the live updater and the scraper thread; shutdown stops the updater). It passed on the old `@app.on_event` hooks, then stayed green after moving them to a FastAPI `lifespan` handler. Also: `datetime.utcnow()` → `database.utcnow()` (naive UTC; 8 column defaults, 3 calls) and timezone-aware expiry in `auth.py`; `declarative_base` imported from `sqlalchemy.orm`; `pyproject.toml` sets `asyncio_default_fixture_loop_scope`; the 7 `@validator`s in `validators.py` → `@field_validator` + `@classmethod`, with the date-range check using `ValidationInfo.data`. Checked by hand that a reversed range is still rejected.
- Evidence: bare `pytest` → `124 passed in 13.79s`, with no warnings line (was 183 warnings).
- Metrics: tests 120 → 124; tests that can't fail 1 → 0; warnings 183 → 0.

### 2026-12-02 · T0.7 · pre-apply README (done)

- Replaced the old README (lines from different sections had run together; it described JSON storage, GPT-4o as the engine, and a LICENSE that didn't exist).
- New README sections: what PuckIQ does today (ingest, identity and validation, real data instead of estimates, reconciliation jobs, storage, JSON logging, admin-only writes); a boxed note that today's win percentages are GPT-4o text and are being replaced (D7); a mermaid diagram of the current architecture; quick start (venv and Docker); tests with a per-file table and the bugs found and fixed; the API table generated from the app's actual routes with each route's access level; the known `/api/live-scores` 500 (T0.2h); the roadmap as unchecked items (S3/MinIO landing, DuckDB, dbt, Airflow, Discord DQ alerts, xG, trained win-probability model, docs/CI, redeploy); project layout; data sources with MoneyPuck credit; license.
- Claim checks run against the code: the route list and access levels came from introspecting `app.routes`; the weekly job wording was corrected after reading `weekly_cleanup_job` (it re-scrapes 7 days, then logs unresolved); "request bodies are validated" was narrowed to write endpoints (`/api/analyze` still takes a dict); the analytics user filter was confirmed in code. All file links resolve.
- Found while checking: `docker-compose.yml` sets `ENVIRONMENT: production` with a placeholder `JWT_SECRET_KEY` default, so since T0.2d `docker compose up` refuses to start until a real key is set. Verified: `ENVIRONMENT=production JWT_SECRET_KEY=your-secret-key-change-in-production python -c "import auth"` → `RuntimeError: Set JWT_SECRET_KEY ...`. The README quick start now generates a key into `.env` first; the compose file itself is unchanged (deploy config, needs the user's OK).
- "All offline" verified: bare `pytest` with `HTTP_PROXY`/`HTTPS_PROXY` pointed at a dead port → `120 passed in 13.45s`.
- Not claimed: anything on the roadmap, a live deployment, or the old "37-test suite" wording.

### 2026-12-02 · T0.3 · repo hygiene (done)

- Git author: already `Ahmed Alami` (global config); all 14 branch commits use it. Nothing to change.
- `skateiq.db` untracked (`git rm --cached`; the local 86 KB copy stays for development). `.gitignore` now ignores `*.db`, `*.sqlite3`, `warehouse/` (the future DuckDB file) and `logs/`.
- `CODE_AUDIT_REPORT.md`, `FEATURES.md`, `IMPLEMENTATION_GUIDE.md`, `DOCKER_QUICKSTART.md`, `DEPLOYMENT.md` moved to `docs/` (git renames), each with a banner saying it's a historical SkateIQ-era document and partly out of date.
- Removed as dead: `migrate_json_to_db.py` and `data/predictions.json` (JSON-storage leftovers, referenced by nothing but the README's file tree).
- Kept on purpose: `migrate_live_scores.py` (all three deploy scripts run it), `test_live_scores.html` (served at `/live-scores-test`), `middleware.py` (unused `RateLimitMiddleware`, starting point for T0.2i), `config.py` (settings class, for T0.4).
- Added `LICENSE` (MIT, Copyright (c) 2025-2026 Ahmed Alami), matching the README's existing MIT badge and "see the LICENSE file" line.
- Deferred to T0.7: README endpoint list and file tree (T0.7 rewrites the whole README next, so fixing them twice would be wasted work).
- Evidence: bare `pytest` → `120 passed, 183 warnings in 13.56s`; app smoke test with `TestClient`: `/health 200`, `/live-scores-test 200`; `git check-ignore -v skateiq.db` → `.gitignore:52:*.db`.
- Metrics: tracked files at repo root 47 → 41 (5 docs moved, 2 removed, LICENSE added, `skateiq.db` untracked).

### 2026-12-02 · T0.2d · admin-only writes, validated bodies, no public JWT secret (done)

Test-first. `test_security.py` (21 cases) runs the app with `TestClient` on a throwaway SQLite DB (dependency override on `database.get_db`) with a regular user and an admin.

- RED (status codes, after adding only the `set_admin` test helper): anonymous `POST /api/update-result` and `/api/predictions/lock` → 200; a regular user → 200 on all admin routes; bad bodies → 400/500 instead of 422; a token forged with the public placeholder secret decoded fine (`{'sub': 'boss'}`). `POST /api/admin/scrape-results?days_back=500` from a logged-in user really started scraping 500 days of NHL scores (the run hung until killed), which proves the unbounded-scrape abuse.
- JWT secret: `auth.py` defaulted to the placeholder `your-secret-key-change-this-in-production` and read `SECRET_KEY`, while `docker-compose.prod.yml` only sets `JWT_SECRET_KEY`, so production most likely signed tokens with a key printed in the repo. Now `resolve_secret_key()` reads `JWT_SECRET_KEY` then `SECRET_KEY`, rejects known placeholders, refuses to start with `ENVIRONMENT=production` and no real key, and otherwise uses a random per-process key. `.env.example` documents it.
- Admins: new `users.is_admin` column (default false), `require_admin` dependency (401 not logged in, 403 not admin), `set_admin()` and the CLI `python auth.py make-admin|revoke-admin <username>`.
- Routes: `/api/update-result` (`ResultUpdate` model: names 2–60 chars, `YYYY-MM-DD` date, `winner` home/away), `/api/predictions/lock` (`GameRef` model), `/api/admin/scrape-results` (`days_back` 1–14), `/api/admin/unresolved-predictions` (`days_back` 1–60) and `/api/live-scores/refresh` (anyone could trigger NHL API calls and a websocket broadcast) all require an admin.
- Not migrated: an existing Postgres `users` table would need `ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT false` (no Alembic yet). The old droplet's DB is gone (D9), so new deployments get it from `create_all`.
- New findings → T0.2h (`/api/live-scores` and `/refresh` always 500: missing `date` argument) and T0.2i (public `/api/analyze` has no rate limit).
- GREEN: `test_security.py` → `21 passed`; bare `pytest` → `120 passed, 183 warnings in 13.49s`. New warnings are `utcnow()` deprecations in `auth.py`/`database.py` now exercised by tests (added to T0.2b). Test fixtures dispose their engines (0 unclosed-database warnings).
- Red-green proof: removing `require_admin` from `/api/update-result` → `2 failed`; restoring the old placeholder default → the forged-token test failed; restored → `21 passed`.
- Metrics: tests 99 → 120. Unauthenticated write/admin routes: 3 → 0; routes open to any logged-in user: 2 → 0.

### 2026-12-02 · T0.2g · one team identity, so finished games reconcile (done)

Started as the Utah Mammoth naming check and turned out to be why automatic result reconciliation never worked, for any team.

- Repro on the old code (throwaway SQLite DB, real 2026-12-01 scores, prediction stored exactly the way `/api/analyze` stored it): stored `'New Jersey Devils' 'San Jose Sharks' game_date='2026-12-01 00:00:00'`; scraper searched `'Devils' 'Sharks' '2026-12-01'` → `{'updated': 0, 'not_found': 9}`. Two mismatches: the score feed only has short names plus abbreviations, while predictions are stored under full names; and `game_date` is a `String(10)` column that the app filled with a `datetime`. The same name mismatch broke the prediction-lock check (locks were never found or enforced), and `/api/update-result` and `/api/predictions/lock` would have crashed on `prediction.game_date.isoformat()` (a string has no `.isoformat()`).
- Test-first. `test_reconciliation.py` (28 cases): the registry, date normalization, MoneyPuck lookups, and end to end store → scrape → reconcile and store → lock check on a throwaway SQLite DB with a real day of scores (`tests_fixtures/score_2026-12-01.json`, one request), plus a Utah variant. RED: all failed for the missing `teams` module and `store_prediction`; the 6 MoneyPuck cases added afterwards showed 3 real failures ("Mammoth" → `MAM`, "Devils" → `DEV`, no Arizona fallback for "Utah Mammoth").
- New `teams.py`: abbreviation → canonical name for 32 teams plus Arizona, aliases (short names, full names, abbreviations, "Montréal", "Mammoth", "Utah Hockey Club"), `HISTORICAL_CODES` (UTA → ARI for older MoneyPuck seasons), `game_date_str()`. Utah's canonical name is now "Utah Mammoth".
- App: `normalize_team_name`, `get_team_abbrev` and MoneyPuck's name maps use the registry; the three copies of the team table are gone. New `store_prediction()` upserts on (canonical home, canonical away, `YYYY-MM-DD`), and `/api/analyze` uses it. `/api/update-result` and `/api/predictions/lock` look rows up with the same keys and return the date string. The scraper and the lock check build names from the feed's abbreviations. UI emoji for Utah Mammoth added.
- Not migrated: rows already stored with `'YYYY-MM-DD 00:00:00'` dates or "Utah Hockey Club" (only on the old droplet's database, which is gone, D9).
- GREEN: bare `pytest` → `99 passed, 47 warnings in 6.21s`. The 30 new warnings are `datetime.utcnow()` deprecations in `database.py`, first exercised now that tests write rows; added to T0.2b.
- Red-green proof: putting the scraper back on feed short names → `4 failed, 24 passed`; restored → `28 passed`.
- Real run (one request, throwaway DB, names as the UI sends them): stored Devils–Sharks, Kings–Golden Knights, Red Wings–Flames for 2026-12-01 → `{'updated': 3, 'not_found': 6}`, e.g. `San Jose Sharks @ New Jersey Devils: 2-5, winner=home, correct=True`.
- Metrics: tests 71 → 99. Copies of the team table: 3 → 1. Stored predictions the scraper could reconcile: 0 → all.

### 2026-12-02 · T0.2f · real rosters replace placeholder names (done)

Test-first. `test_rosters.py` (5 tests) uses a real club-stats snapshot captured with one request (`tests_fixtures/club_stats_njd.json`, 24 skaters, 3 goalies).

- RED: `5 failed` (no `nhl_rosters` module; placeholder strings in `moneypuck_service.py`; prompt fell back to "top-line forwards" and "TBD").
- New `nhl_rosters.py`: `RosterService` fetches `/v1/club-stats/{team}/now` through `fetch_json`, caches each team for 30 minutes, and ranks for real: top 3 forwards and top 2 defensemen by points, goalies by games started. On failure: empty lists with `source: "unavailable"` (or the last good copy).
- `NHLDataFetcher.get_team_roster_summary` now just uses `RosterService`. Deleted `MoneyPuckService.get_team_roster` (the placeholder generator) and the old `/roster` parsing it was hiding.
- Prompt: lists are labeled as top forwards by points and goalies by starts; an empty list says "unavailable … do not name any players / a goalie". The stale instruction that warned against "Forward 1" placeholders is replaced by "use only the names listed".
- Updated T0.2e's roster retry test to the club-stats payload; it still asserts one failed attempt plus a retry.
- GREEN: bare `pytest` → `71 passed, 17 warnings in 5.54s`.
- Red-green proof: making the fetcher return a "NJD Forward 1" placeholder → `4 failed, 1 passed`; restored → `5 passed`.
- Real run (two requests): NJD `F: Jack Hughes, Jesper Bratt, Nico Hischier | D: Luke Hughes, Dougie Hamilton | G: Connor Hellebuyck, Jake Allen`; NYR `F: Alexis Lafrenière, Mika Zibanejad, J.T. Miller | D: Adam Fox, Vladislav Gavrikov | G: Dylan Garand, Joonas Korpisalo`.
- Metrics: tests 66 → 71. Placeholder player names sent to the prompt: every team → 0.

### 2026-12-02 · T0.2c · real standings replace invented records (done)

Test-first. `test_standings.py` (6 tests) uses a real standings snapshot captured with one request (`tests_fixtures/standings_now.json`: NJD, NYR, UTA as of 2026-12-02) and fakes `api_utils._http_get`.

- RED: `6 failed` (no `nhl_standings` module; prompt printed `None`; no `heuristic_probabilities`).
- New `nhl_standings.py`: `StandingsService` fetches `/v1/standings/now` through `fetch_json` (retry/backoff), caches the 32-team table for 30 minutes, keeps the last good table if a refresh fails, and maps a row to wins, losses, OTL, GP, points, point %, streak (e.g. `W5`), last-10, home and road records.
- `moneypuck_service.get_team_stats`: the goal-differential estimates (wins = GP × pts% × 0.6, and so on) are deleted. Records come from standings; if standings are unavailable every record field is `None` with `record_source: "unavailable"`. `_get_default_stats` no longer claims a 0-0-0 record. MoneyPuck still supplies goals, xG, Corsi, Fenwick, PP/PK and high-danger numbers.
- `nhl_daily_predictions.py`: the fallback formula moved into `heuristic_probabilities()` (missing record fields count as neutral 0.5 instead of crashing); the preview prompt prints "unavailable" instead of `None` and credits NHL standings as the record source. The web page doesn't display these fields, so nothing renders "null".
- GREEN: bare `pytest` → `66 passed, 17 warnings in 5.48s` (same 17 warnings as after T0.2e).
- Red-green proof: replacing the standings lookup with `record = None` → `2 failed, 4 passed`; restored → `6 passed`.
- Real run (two requests: MoneyPuck CSV + standings): NJD `nhl_standings | 20-8-0 | 40 pts | L10 7-3-0 | W5 | home 13-3-0 | road 7-5-0 | xGF 101.65`; NYR `14-12-1 | 29 pts | L10 5-5-0 | L1 | home 10-4-0 | road 4-8-1`.
- Also fixed: `test_app_configures_json_logging` now clears `LOG_FORMAT` itself, so a shell with `LOG_FORMAT=text` can't fail it. That makes the test hermetic; it doesn't weaken it.
- New finding → T0.2f: `get_team_roster` returns placeholder player names for every team, which also blocks the real NHL roster fallback.
- Metrics: tests 60 → 66. Invented record fields in team stats: 9 → 0. Resume claim "ingests standings from the NHL API" is now true.

### 2026-12-02 · T0.2e · retry and structured logging wired into the app (done)

Test-first. New file `test_http_and_logging.py` (13 test functions, 22 cases with parametrization). It never touches the network: it fakes `api_utils._http_get` / `_async_http_get_json` with getters that fail once with a connection error, and makes any direct `requests`, `aiohttp` or pandas-URL call fail the test.

- RED: `16 failed, 1 passed` (the one pass was `live_scores.py`, which already had no prints). Failures were the missing feature: no `fetch_json`, 404s retried 4 times, `setup_logging` had no JSON option, 71 prints.
- `api_utils.py`: `retry_with_backoff` no longer retries permanent HTTP errors (4xx), only transient ones (408/429/5xx, connection errors), so a 404 isn't sent 4 times to the NHL API. Added `fetch_json`, `fetch_text`, `fetch_json_async` (shared session, `PuckIQ/0.1` User-Agent, 3 retries, exponential backoff capped at 30 s) and `HTTPStatusError`.
- Call sites moved onto it: `nhl_daily_predictions.py` (today's games, TheSportsDB fallback, roster fallback, `/api/games/{date}`), `moneypuck_service.py` (two score calls, and the teams CSV via `fetch_text` instead of `pd.read_csv(url)`), `game_result_scraper.py`, `live_scores.py` (scores, game summary). Unused `requests.Session` objects removed.
- `logging_config.py`: JSON formatter from `python-json-logger` (one object per line, `extra` fields become keys), on by default, `LOG_FORMAT=text` for colored console output. The app calls `setup_logging()` at startup; library modules no longer call `logging.basicConfig`.
- 40 app-code prints became logger calls at error/warning/info/debug, and 3 `traceback.print_exc()` calls became `logger.exception`. CLI output under `if __name__ == "__main__":` stays as print. I refined the print test to allow that before it ever passed.
- GREEN: bare `pytest` → `60 passed, 17 warnings in 5.48s`. The 8 extra warnings are FastAPI's `on_event` deprecation, first seen because tests now import the app; added to T0.2b.
- Red-green proof: removing the 4xx check and restoring `pd.read_csv(url)` → `test_retry_does_not_retry_client_errors` and `test_moneypuck_team_csv_retries` failed (`2 failed`); restored → `2 passed`.
- Real run (one request): `NHLDataFetcher().get_todays_games()` against the live NHL API returned 3 games, with JSON logs, e.g. `{"levelname": "INFO", "name": "puckiq.app", "message": "... Returning 3 NHL games", "funcName": "get_todays_games", ...}`.
- Metrics: tests 38 → 60 (37 → 59 that can fail; T0.2a fixes the last one). External HTTP call sites using retry/backoff: 0 of 10 → 10 of 10. App-code print calls: 40 → 0.

### 2026-12-02 · T0.2 · audit (done)

Method: read the import graph, entry points, routes and data paths with `Select-String`/`Grep` over every `.py`, `Dockerfile`, compose files, `render.yaml`, `deploy.yml` and `README.md`. No code changed.

**Entry point.** `Dockerfile` runs `python nhl_daily_predictions.py` (FastAPI, 1,525 lines, 25 routes plus a websocket). `render.yaml` runs the same module with uvicorn.

**Module map (who imports what).**
- Used by the app: `nhl_daily_predictions.py` → `moneypuck_service`, `live_scores`, `game_result_scraper`, `database`, `auth`, `analytics`, `analytics_html`, `nhl_html`.
- Used only by tests: `api_utils` (retry/backoff client), `caching` (TTL/LRU), `validators`, `exceptions`. `test_suite.py`'s 37 tests cover these four modules, which the running app never imports.
- Used by nothing: `config`, `logging_config` (colored plain-text logging; corrected in T0.2e, it was never JSON), `middleware`. One-off scripts: `migrate_json_to_db.py`, `migrate_live_scores.py`.

**Storage.** SQLAlchemy ORM (`database.py`): `Prediction`, `AccuracyStats`, `User`. `DATABASE_URL` decides the engine: unset → `sqlite:///./skateiq.db`; `docker-compose.prod.yml` sets a `postgres:15-alpine` URL. So Postgres was the production store on the droplet; SQLite is the local default. `data/predictions.json` and `migrate_json_to_db.py` are leftovers from an earlier JSON version. The README still says "JSON-based prediction history", lists "PostgreSQL database migration" as a future item, and points to a LICENSE file that doesn't exist.

**Deploy.** `.github/workflows/deploy.yml` triggers a webhook on the Digital Ocean droplet on every push to `main` (the droplet is currently gone; D9). `render.yaml` declares no database. Both describe the same app; the Digital Ocean path is the one with Postgres.

**Data sources actually called.** NHL API: `/score/{date}` (the daily schedule and results) and `/roster/{team}` (fallback). MoneyPuck: season team CSV via pandas. No NHL standings endpoint is called anywhere.

**Serious findings.**
1. Invented records: wins, losses, OTL, points, point %, streak, last-10 and home/road splits are estimated from goal differential (`moneypuck_service.py:181-232`, e.g. `estimated_wins = int(games_played * estimated_points_pct * 0.6)`), then shown to GPT-4o as fact and used by the fallback heuristic. → T0.2c.
2. Win probabilities are GPT-4o text, regex-parsed (already logged). → T5.3/T5.4 (D7).
3. Unauthenticated writes: `/api/update-result` (raw dict, no auth) and `/api/predictions/lock`; `/api/admin/scrape-results` allows any logged-in user. The analytics routes take an optional user and don't require one. → T0.2d.
4. The tested code isn't the running code (see module map). → T0.2e.

**Resume claims vs code** (`private/resume.tex`, PuckIQ bullets):

| Claim | Verdict | Evidence |
|---|---|---|
| Ingests schedules from the NHL API | True | `/score/{date}` in `nhl_daily_predictions.py`, `game_result_scraper.py`, `live_scores.py` |
| Ingests rosters | True | MoneyPuck primary, NHL `/roster/{team}` fallback |
| Ingests standings | **False** | No standings endpoint; records are estimated (finding 1) |
| MoneyPuck CSVs with pandas | True | `moneypuck_service.py:108` `pd.read_csv` |
| TTL/LRU caching | Half | TTL caches in the app (`PredictionCache`, MoneyPuck cache); LRU exists only in unused `caching.py` |
| Validates inputs | Weak | Pydantic request models for analyze/register; `validators.py` unused; `/api/update-result` takes a raw dict |
| Predictions and accuracy stats in PostgreSQL via SQLAlchemy | True (in production) | ORM in `database.py`; Postgres in `docker-compose.prod.yml`; SQLite locally |
| GPT-4o matchup analysis | True | `nhl_daily_predictions.py:574` |
| Daily and weekly jobs reconcile games with predictions | True | `schedule` jobs: daily 02:00 scrape, Monday 03:00 cleanup (`game_result_scraper.py:230-233`) |
| Team renames and name normalization | True (teams) | Team-name map incl. Arizona → Utah (`nhl_daily_predictions.py:49-86`) |
| Retry with backoff | **False in the app** | Only in `api_utils.py`, which the app doesn't import; app calls use `timeout=10`, no retry |
| Structured logging | **False in the app** | `logging_config.py` (plain text, not JSON) is imported by nothing; app uses `print` and plain `logging` |
| JWT authentication | True, partial | `auth.py` (python-jose, bcrypt); register/login/me routes; most routes don't require it |
| 37-test pytest suite | True count, misleading | 37 tests, all on modules the app doesn't run; `test_accuracy.py` can't fail (T0.2a) |
| Deployed with Docker Compose and GitHub Actions to Digital Ocean | Was true | Config exists; droplet is gone (D9) |

Metrics: 20 Python files; 24 HTTP routes + 1 websocket; 3 ORM tables; resume claims checked = 15 (true 7, partial or outdated 5, false 3). Suite unchanged (no code touched): bare `pytest` → `38 passed, 9 warnings in 4.76s`.

### 2026-12-02 · plan audit (no task id)

- Replaced plan.md with the Snowflake version (D1), keeping T0.1's status and log.
- Audited it against the installed skills (`test-driven-development`, `verification-before-completion`, `domain-modeling`, `grilling`) and the repo. Changes: the protocol now requires red-first tests, a full bare-`pytest` run and red-green proof for regressions; acceptance boxes need a Log entry as evidence; the decisions queue runs in rounds with dependencies, adding apply date (1) and live host (7); new tasks T0.2a (test that can't fail), T0.2b (Pydantic v2, 0 warnings), T0.7 (pre-apply README, since the new plan had dropped it), T0.8 (glossary + ADR); T0.2 seeded with facts already found; T0.6 warns that `deploy.yml` deploys on push to `main`; T6.3 points at `private/` and no longer describes stale bullets; Skills section lists only installed skills.
- Resumes: copies of `resume.tex`/`.pdf` and `resume_target_DO_NOT_SEND.tex`/`.pdf` live in `private/`, which is excluded through `.git/info/exclude` (local only, never committed).
