-- MoneyPuck's season skaters file (data from MoneyPuck.com): one row per player, team and situation.
select
    season,
    player_id,
    name as player_name,
    team,
    position,
    situation,
    games_played,
    icetime_seconds,
    game_score,
    goals,
    primary_assists,
    secondary_assists,
    onice_xgf,
    onice_xga
from {{ source('raw', 'moneypuck_skaters') }}
where player_id is not null
