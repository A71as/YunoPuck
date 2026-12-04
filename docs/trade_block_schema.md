# Trade Block data schema

How players, teams, contracts and seasons link, from the lake to the page. Column-level descriptions live in the dbt
YAML (`dbt/yunopuck/models/trade_block.yml`, `models/sources.yml`, `seeds/seeds.yml`) and flow into
`docs/data_dictionary.md` when `python -m yunopuck.docs` is run against a built warehouse.

Keys that join everything:

- **Player**: the NHL player id (`player_id`), the same number in the NHL roster files, MoneyPuck's `playerId` and `data/contracts.csv`.
- **Team**: the three-letter NHL abbreviation (`teams.abbrev`).
- **Season**: the 8-digit integer, e.g. `20262027` (MoneyPuck's start year `2026` is converted on load).

## Sources and where they land

| Source | Lake key | Warehouse raw table | Refreshed |
|---|---|---|---|
| MoneyPuck `skaters.csv` | `moneypuck/skaters/season=…/skaters.csv` | `raw.moneypuck_skaters` | daily, current season |
| MoneyPuck `goalies.csv` | `moneypuck/goalies/season=…/goalies.csv` | `raw.moneypuck_goalies` | daily |
| MoneyPuck `lines.csv` | `moneypuck/lines/season=…/lines.csv` | `raw.moneypuck_lines` | daily |
| NHL roster snapshot (headshots, birth dates) | `nhl/roster/season=…/team=….json` | `raw.nhl_rosters` | daily |
| `data/contracts.csv` (hand-kept) | dbt seed | `marts.contracts` | every `dbt build` |
| `data/cap_ceiling.csv` (hand-kept) | dbt seed | `marts.cap_ceiling` | every `dbt build` |

MoneyPuck.com must be credited wherever anything built from its files is shown; the page and the site footer do.

## Warehouse (DuckDB)

| Table | Grain / key | Links |
|---|---|---|
| `staging.stg_nhl_rosters` | one row per player on a team snapshot | `player_id`, `team`, `season` |
| `staging.stg_mp_skaters` | player, team, situation | `player_id`, `team` |
| `staging.stg_mp_goalies` | goalie, team, situation | `player_id`, `team` |
| `staging.stg_mp_lines` | line or pairing, team, situation | `team` |
| `marts.mart_skater_season_stats` | **(season, player_id)**: all situations, traded players summed | `team` = most ice time; has `xg_diff_per60`, `game_score` |
| `marts.mart_goalie_season_stats` | **(season, player_id)** | `save_pct`, `gsax`, `gsax_per60`, `games_played` |
| `marts.mart_team_lines` | **(season, team, line_type, line_rank)**: five-on-five | `line_type` = line / pairing |
| `marts.mart_player_headshots` | **(season, player_id)** | `headshot_url`, `birth_date` |
| `marts.contracts` (seed) | **player_id** (unique), one current contract | `team_abbrev` -> `teams.abbrev` |
| `marts.cap_ceiling` (seed) | **season** (unique) | |

dbt tests: unique and not-null keys; `contracts.expiry_status` accepted values `UFA` / `RFA`; `contracts.team_abbrev`
must exist in `teams`; no negative `cap_hit` or `cap_ceiling` (singular test). An empty CSV passes: the page then says
"Cap data not loaded yet".

## App database (what the page reads; filled by `yunopuck.pipeline.export_trade_block`)

Replaced in one transaction on each run (idempotent). Alembic revision `0003`.

| Table | Key | Content |
|---|---|---|
| `trade_block_players` | `player_id` | one row per player: team, position, headshot, birth date, season stats, both impact metrics, goalie stats, and the contract (`cap_hit`, `contract_end_season`, `expiry_status`) when one is on file |
| `trade_block_lines` | `(team, line_type, line_rank)` | player ids and names of each line or pairing, five-on-five minutes |
| `trade_block_caps` | `season` | cap ceiling |
| `trade_block_meta` | `id = 1` | season covered, number of contracts on file |

## Filling the hand-kept files

`data/contracts.csv` columns: `player_id` (NHL id), `player_name`, `team_abbrev`, `position` (C/L/R/D/G), `cap_hit`
(dollars, e.g. `8500000`), `contract_end_season` (e.g. `20272028`), `expiry_status` (`UFA` or `RFA`), `signed_season`,
`source_note` (where the number came from). One row per player. Cap sites do not allow scraping and there is no paid
feed, so nothing is invented: the file ships with only its header.

`data/cap_ceiling.csv` columns: `season` (e.g. `20262027`), `cap_ceiling` (dollars, from the NHL's published figure).

## Impact metrics (two, labeled separately)

1. **On-ice xG +/- per 60** = (on-ice expected goals for - on-ice expected goals against) / minutes * 60, all situations (MoneyPuck `OnIce_F_xGoals`, `OnIce_A_xGoals`, `icetime`).
2. **Game Score**: MoneyPuck's `gameScore` (season total, and per game).

Goalies: games played (MoneyPuck has no starts), save % = 1 - goals / shots on goal, GSAx = expected goals - goals.

## Fit estimate

For a team with cap space, each expiring player whose cap hit fits is compared with the team's lowest-impact regular
(10+ games) at his position: (candidate rate - that regular's rate) x the regular's minutes per game x 82 / 60 for
skaters; (GSAx per 60 gap) x 41 games for goalies. It is an estimate for a full season, not a forecast.
