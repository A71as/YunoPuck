# DuckDB is the warehouse, not Snowflake

The warehouse is a DuckDB file that reads raw files straight from the landing zone (local folder now, S3 later), transformed with dbt-duckdb. The target job posting lists Snowflake only as an example next to AWS, a Snowflake trial expires, and DuckDB is free, columnar, SQL-first and runs anywhere the pipeline runs, including CI. Models avoid Snowflake-only SQL (or hide it behind macros), so the same dbt project can be pointed at Snowflake later (planned optional task T6.4).

## Considered Options

- **Snowflake trial from the start:** the closest match to the posting's examples, but the trial clock would run during setup work, and the project would stop working when it ends.
- **PostgreSQL as the warehouse:** already in the stack, but row-oriented and a poor fit for scanning play-by-play at season scale.

## Consequences

DuckDB allows one writer at a time, so pipeline tasks that write to the warehouse run one after another (one dbt thread). Loads use `read_json` / `read_csv` instead of Snowflake's `COPY INTO`, and idempotency comes from a load manifest table instead of Snowflake's load history.
