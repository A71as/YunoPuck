-- One row per player on a team's landed NHL roster snapshot (forwards, defensemen and goalies), with the
-- headshot URL (assets.nhle.com) and birth date. The snapshot is re-landed daily, so it is the current roster.
with rosters as (
    select
        season,
        team,
        payload
    from {{ source('raw', 'nhl_rosters') }}
),

spots as (
    select
        season,
        team,
        unnest(cast(payload -> '$.forwards' as json[])) as p
    from rosters
    union all
    select
        season,
        team,
        unnest(cast(payload -> '$.defensemen' as json[])) as p
    from rosters
    union all
    select
        season,
        team,
        unnest(cast(payload -> '$.goalies' as json[])) as p
    from rosters
)

select
    season,
    team,
    cast(p ->> '$.id' as bigint) as player_id,
    p ->> '$.firstName.default' as first_name,
    p ->> '$.lastName.default' as last_name,
    (p ->> '$.firstName.default') || ' ' || (p ->> '$.lastName.default') as full_name,
    p ->> '$.positionCode' as position_code,
    p ->> '$.headshot' as headshot_url,
    try_cast(p ->> '$.birthDate' as date) as birth_date,
    try_cast(p ->> '$.sweaterNumber' as integer) as sweater_number
from spots
