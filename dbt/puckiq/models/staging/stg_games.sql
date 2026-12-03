-- One row per finished game, typed out of the raw play-by-play payload.
select
    game_id,
    season,
    game_type,
    game_date,
    home_abbrev,
    away_abbrev,
    cast(payload->>'$.homeTeam.id' as integer)            as home_team_id,
    cast(payload->>'$.awayTeam.id' as integer)            as away_team_id,
    cast(payload->>'$.homeTeam.score' as integer)         as home_score,
    cast(payload->>'$.awayTeam.score' as integer)         as away_score,
    cast(payload->>'$.homeTeam.sog' as integer)           as home_shots_on_goal,
    cast(payload->>'$.awayTeam.sog' as integer)           as away_shots_on_goal,
    payload->>'$.gameOutcome.lastPeriodType'              as last_period_type,   -- REG / OT / SO
    payload->>'$.venue.default'                           as venue,
    cast(payload->>'$.startTimeUTC' as timestamp)         as start_time_utc,
    loaded_at
from {{ source('raw', 'play_by_play') }}
