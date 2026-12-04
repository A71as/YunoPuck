-- One row per finished game: the loader's columns plus fields typed out of the game's summary (raw.games, the
-- NHL file without its plays and roster lists), so no query reads every whole file at once.
select
    p.game_id,
    p.season,
    p.game_type,
    p.game_date,
    p.home_abbrev,
    p.away_abbrev,
    cast(g.game ->> '$.homeTeam.id' as integer) as home_team_id,
    cast(g.game ->> '$.awayTeam.id' as integer) as away_team_id,
    cast(g.game ->> '$.homeTeam.score' as integer) as home_score,
    cast(g.game ->> '$.awayTeam.score' as integer) as away_score,
    cast(g.game ->> '$.homeTeam.sog' as integer) as home_shots_on_goal,
    cast(g.game ->> '$.awayTeam.sog' as integer) as away_shots_on_goal,
    g.game ->> '$.gameOutcome.lastPeriodType' as last_period_type,   -- REG / OT / SO
    g.game ->> '$.venue.default' as venue,
    cast(g.game ->> '$.startTimeUTC' as timestamp) as start_time_utc,
    p.loaded_at
from {{ source('raw', 'play_by_play') }} as p
inner join {{ source('raw', 'games') }} as g on p.game_id = g.game_id
