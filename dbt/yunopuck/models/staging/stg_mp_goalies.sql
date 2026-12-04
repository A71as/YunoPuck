-- MoneyPuck's season goalies file (data from MoneyPuck.com): one row per goalie, team and situation.
select
    season,
    player_id,
    name as player_name,
    team,
    situation,
    games_played,
    icetime_seconds,
    xgoals,
    goals,
    shots_on_goal
from {{ source('raw', 'moneypuck_goalies') }}
where player_id is not null
