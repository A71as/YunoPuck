-- Forward lines and defense pairings by team, five-on-five, ranked by ice time within the team and type
-- (line_rank 1 = the most-used line). `line_name` lists the players as MoneyPuck writes it.
select
    season,
    team,
    line_type,
    line_name,
    games_played,
    icetime_seconds / 60.0 as toi_minutes,
    row_number() over (
        partition by season, team, line_type
        order by icetime_seconds desc, line_name asc
    ) as line_rank
from {{ ref('stg_mp_lines') }}
where situation = '5on5'
