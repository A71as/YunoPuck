-- A cap hit or a cap ceiling below zero is a typo in the hand-kept CSVs.
select
    player_id,
    cap_hit
from {{ ref('contracts') }}
where cap_hit < 0
union all
select
    season as player_id,
    cap_ceiling as cap_hit
from {{ ref('cap_ceiling') }}
where cap_ceiling < 0
