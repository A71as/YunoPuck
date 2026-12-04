-- One row per player per season from the landed NHL roster snapshots: headshot URL and birth date (for age).
select
    season,
    player_id,
    team,
    full_name,
    position_code,
    headshot_url,
    birth_date
from (
    select
        *,
        row_number() over (partition by season, player_id order by team) as pick
    from {{ ref('stg_nhl_rosters') }}
)
where pick = 1
