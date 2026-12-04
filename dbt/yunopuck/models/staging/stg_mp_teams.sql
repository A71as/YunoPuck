-- MoneyPuck's season teams file (data from MoneyPuck.com): one row per team and situation.
select
    season,
    team,
    situation,
    games_played,
    icetime_seconds,
    xgoals_for,
    xgoals_against,
    goals_for,
    goals_against,
    shot_attempts_for,
    shot_attempts_against,
    corsi_pct
from {{ source('raw', 'moneypuck_teams') }}
where team is not null
