-- One row per play event. Clock strings become seconds; nested details become columns.
with plays as (
    select
        game_id,
        unnest(cast(payload->'$.plays' as json[])) as play
    from {{ source('raw', 'play_by_play') }}
)

select
    game_id,
    cast(play->>'$.eventId' as integer)                         as event_id,
    cast(play->>'$.sortOrder' as integer)                       as sort_order,
    cast(play->>'$.periodDescriptor.number' as integer)         as period,
    play->>'$.periodDescriptor.periodType'                      as period_type,      -- REG / OT / SO
    cast(split_part(play->>'$.timeInPeriod', ':', 1) as integer) * 60
        + cast(split_part(play->>'$.timeInPeriod', ':', 2) as integer)
                                                                as period_seconds,
    play->>'$.typeDescKey'                                      as event_type,
    play->>'$.situationCode'                                    as situation_code,  -- away G, away skaters, home skaters, home G
    play->>'$.homeTeamDefendingSide'                            as home_defending_side,
    cast(play->>'$.details.eventOwnerTeamId' as integer)        as event_team_id,
    cast(play->>'$.details.xCoord' as integer)                  as x,
    cast(play->>'$.details.yCoord' as integer)                  as y,
    play->>'$.details.zoneCode'                                 as zone,
    play->>'$.details.shotType'                                 as shot_type,
    cast(coalesce(play->>'$.details.shootingPlayerId',
                  play->>'$.details.scoringPlayerId') as bigint) as shooter_id,
    cast(play->>'$.details.goalieInNetId' as bigint)            as goalie_id
from plays
