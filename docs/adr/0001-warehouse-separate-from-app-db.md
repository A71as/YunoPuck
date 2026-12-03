# Analytics warehouse is separate from the app database

The web app keeps PostgreSQL for its own transactional data (users, predictions, locks, accuracy statistics), and all analytics data lives in a separate warehouse that the pipeline rebuilds from raw files. The app takes concurrent small writes from users and must stay up; the warehouse takes large batch loads and can be dropped and rebuilt from the landing zone at any time. Mixing the two would tie app availability to batch jobs and make the warehouse impossible to rebuild safely.

## Considered Options

- **One PostgreSQL database for both:** simplest to run, but batch loads and dbt rebuilds would compete with app traffic, and a rebuild would put app tables at risk.
- **Warehouse only, app reads the warehouse:** the embedded warehouse (see 0002) has a single writer and isn't built for concurrent web writes.

## Consequences

The app gets analytics through a small export of served tables into PostgreSQL (planned, T4.1 / T4.5), not by querying the warehouse directly.
