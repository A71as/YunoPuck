-- One row per player per game: the dressed roster the NHL lists with every play-by-play payload.
-- The loader already split each game's roster into rows (raw.roster_spots).
with spots as (
    select
        game_id,
        spot
    from {{ source('raw', 'roster_spots') }}
)

select
    game_id,
    cast(spot ->> '$.playerId' as bigint) as player_id,
    cast(spot ->> '$.teamId' as integer) as team_id,
    spot ->> '$.firstName.default' as first_name,
    spot ->> '$.lastName.default' as last_name,
    cast(spot ->> '$.sweaterNumber' as integer) as sweater_number,
    spot ->> '$.positionCode' as position_code      -- C / L / R / D / G
from spots
