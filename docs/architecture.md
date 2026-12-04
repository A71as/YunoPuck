# YunoPuck architecture

How a finished NHL game becomes a tested warehouse row, an expected-goals number, a win probability, and finally a prediction in the web app.

```mermaid
flowchart LR
    api["NHL API<br/>api-web.nhle.com"]

    subgraph ingest["Ingestion (Python)"]
        client["NHLClient<br/>rate limited, retries,<br/>pydantic-validated"]
    end

    subgraph lake["Lake (local disk or S3)"]
        raw_files["nhl/play_by_play/<br/>season=…/game_id=….json<br/>immutable, atomic writes"]
        snap_files["nhl/standings, roster, schedule<br/>daily snapshots, overwritten"]
    end

    subgraph wh["DuckDB warehouse"]
        rawt["raw.play_by_play<br/>raw.load_manifest"]
        stg["staging<br/>stg_games, stg_plays,<br/>int_shot_attempts"]
        marts["marts<br/>fct_games, fct_team_games,<br/>fct_shot_attempts (incremental),<br/>dim_teams, dim_players, fct_player_team_seasons"]
        dq["marts.dq_results"]
        ml["marts.shot_xg, team_game_xg,<br/>forward_predictions, ml_metrics"]
    end

    subgraph models["Models (scikit-learn / XGBoost)"]
        xg["xG model<br/>out-of-fold scoring"]
        win["Win-probability model<br/>Elo + xG + form + rest"]
    end

    subgraph app["Web app (FastAPI)"]
        appdb["app DB<br/>model_predictions"]
        analyze["/api/analyze"]
    end

    discord["Discord<br/>alerts"]

    api --> client --> raw_files
    client --> snap_files
    raw_files -- "read_text, fingerprint manifest" --> rawt
    rawt -- "dbt build (models + 37 tests)" --> stg --> marts
    marts -- "6 data-quality checks" --> dq
    dq -- "failure" --> discord
    marts --> xg --> ml
    ml --> win --> ml
    ml -- "export_predictions" --> appdb --> analyze
```

## The daily DAG (`yunopuck_daily`, 10:00 UTC)

Airflow 3 runs one task per pipeline step. Each step is a plain function in `src/yunopuck/pipeline.py`, tested without Airflow, so a step behaves the same in a test, from the command line, and in the DAG. Any task failure posts to Discord (`on_failure_callback`).

| # | Task | What it does | Writes |
|---|---|---|---|
| 1 | `land` | Lands every finished game of the current season not already in the lake. Resumable. Games in progress are skipped. | lake files |
| 2 | `load_warehouse` | Loads new or changed files (by fingerprint) in parallel batches. One transaction per batch. | `raw.*` |
| 3 | `dbt_build` | Staging views, shot features, marts, plus 37 tests (keys, relationships including every shooter and goalie to a known player, accepted values, and goals that match the final score). | `staging.*`, `marts.fct_*`, `dim_teams`, `dim_players` |
| 4 | `data_quality` | Freshness, duplicates, empty games, missing or new payload keys, and missing shot coordinates. A failure stops the DAG. | `marts.dq_results` |
| 5 | `score_shots` | Rescores every shot out-of-fold with the selected xG recipe. Each season is scored by a model trained only on earlier seasons. | `marts.shot_xg`, `marts.team_game_xg` |
| 6 | `forecast` | Predicts today's unplayed games and keeps the first prediction per game (the live forward test). | `marts.forward_predictions` |
| 6b | `forecast_ahead` (`yunopuck_daily`, after `score_shots`) | Early picks: predicts each unplayed game from today through 7 days ahead, one day per batch, from today's data. Provisional: replaced in full every run and never graded. The noon `forecast` stays the pick that counts. | `marts.early_predictions` |
| 7 | `export_predictions` | Copies new predictions into the app database with the app's team names. Early picks go in as `provisional` rows, replaced by the official pick when it exists and never copied to the graded `predictions` table. | app `model_predictions` |
| – | `land_moneypuck` | Separate branch: re-lands the current season's MoneyPuck shots zip and team CSV (MoneyPuck updates them nightly), validated before writing. Data courtesy of MoneyPuck.com. | lake files |
| – | `land_snapshots` | Separate branch: today's standings, then every team's roster and club schedule (team list from the standings). Fails if any snapshot failed; never blocks the games. | lake files |

`yunopuck_backfill` (manual, `season` parameter) runs the same chain for one past season.

## Design choices

- **The lake is the source of truth.** Raw JSON is stored exactly as received, under deterministic keys. The whole warehouse can be rebuilt from it (see the [runbook](runbook.md)), except the forward test, which is preserved across rebuilds because it can't be regenerated.
- **Idempotent everywhere.** Re-landing overwrites the same key, and reloading skips unchanged fingerprints. dbt's incremental shot model deletes and reinserts whole games. Forecasting keeps the first prediction, and export skips games already exported. A full rerun of the DAG is always safe.
- **DuckDB instead of Snowflake** ([ADR 0002](adr/0002-duckdb-instead-of-snowflake.md)): the same SQL and dbt workflow at zero cost. The dbt models avoid engine-specific SQL where possible.
- **The warehouse is separate from the app DB** ([ADR 0001](adr/0001-warehouse-separate-from-app-db.md)): the app only reads what the export step gives it.
- **Leak-free models:** features use only games before the one being predicted. Model choice is made by season-forward validation, and the 2025-26 test season is never used for tuning. xG features reach the win model only out-of-fold.

See the [data dictionary](data_dictionary.md) for every table and column.
