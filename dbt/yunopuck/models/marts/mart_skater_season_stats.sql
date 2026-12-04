-- One row per skater per season (all situations, all teams): a traded player's team rows are added up and
-- `team` is where he played the most. xg_diff_per60 is on-ice xG for minus against, per 60 minutes.
select
    season,
    player_id,
    arg_max(player_name, icetime_seconds) as player_name,
    arg_max(team, icetime_seconds) as team,
    arg_max(position, icetime_seconds) as position,
    case arg_max(position, icetime_seconds) when 'D' then 'D' else 'F' end as position_group,
    sum(games_played) as games_played,
    sum(icetime_seconds) / 60.0 as toi_minutes,
    sum(goals) as goals,
    sum(primary_assists) + sum(secondary_assists) as assists,
    sum(goals) + sum(primary_assists) + sum(secondary_assists) as points,
    sum(onice_xgf) as onice_xgf,
    sum(onice_xga) as onice_xga,
    case
        when sum(icetime_seconds) > 0
            then (sum(onice_xgf) - sum(onice_xga)) / (sum(icetime_seconds) / 3600.0)
    end as xg_diff_per60,
    sum(game_score) as game_score,
    case when sum(games_played) > 0 then sum(game_score) / sum(games_played) end as game_score_per_game
from {{ ref('stg_mp_skaters') }}
where situation = 'all'
group by season, player_id
