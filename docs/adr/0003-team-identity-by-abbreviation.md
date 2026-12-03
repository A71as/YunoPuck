# Team identity is resolved through the abbreviation; rows store canonical names

Every source names teams differently (the NHL score feed says "Devils" and `NJD`, the UI sends short names, MoneyPuck uses abbreviations, and Utah changed names twice), so `teams.py` resolves every alias to the team abbreviation and stored rows use the canonical full name derived from it. Before this, predictions were stored under full names while the result scraper searched for feed short names, so no finished game was ever matched to its prediction.

## Considered Options

- **Store the abbreviation in new columns:** the cleanest key, but it needs a schema migration on the app database before there is a migration tool (Alembic is planned in T4.5); revisit then.
- **Store whatever name the request used:** the original behavior; it broke reconciliation for every team.

## Consequences

A rename (Utah Hockey Club → Utah Mammoth) changes the canonical name, so rows stored under the old name need a one-off update. A relocation (ARI → UTA) gets a new abbreviation, and historical lookups go through `HISTORICAL_CODES`.
