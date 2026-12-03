-- One row per player per game: the dressed roster the NHL lists with every play-by-play payload.
with spots as (
    select
        game_id,
        unnest(cast(payload->'$.rosterSpots' as json[])) as spot
    from {{ source('raw', 'play_by_play') }}
)

select
    game_id,
    cast(spot->>'$.playerId' as bigint)         as player_id,
    cast(spot->>'$.teamId' as integer)          as team_id,
    spot->>'$.firstName.default'                as first_name,
    spot->>'$.lastName.default'                 as last_name,
    cast(spot->>'$.sweaterNumber' as integer)   as sweater_number,
    spot->>'$.positionCode'                     as position_code      -- C / L / R / D / G
from spots
