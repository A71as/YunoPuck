-- One row per goalie per season (all situations, all teams). MoneyPuck's goalie file has games played, not
-- starts. save_pct = 1 - goals / shots on goal; gsax (goals saved above expected) = xGoals - goals.
select
    season,
    player_id,
    arg_max(player_name, icetime_seconds) as player_name,
    arg_max(team, icetime_seconds) as team,
    sum(games_played) as games_played,
    sum(icetime_seconds) / 60.0 as toi_minutes,
    sum(shots_on_goal) as shots_against,
    sum(goals) as goals_against,
    sum(xgoals) as xgoals_against,
    case when sum(shots_on_goal) > 0 then 1 - sum(goals) / sum(shots_on_goal) end as save_pct,
    sum(xgoals) - sum(goals) as gsax,
    case
        when sum(icetime_seconds) > 0 then (sum(xgoals) - sum(goals)) / (sum(icetime_seconds) / 3600.0)
    end as gsax_per60
from {{ ref('stg_mp_goalies') }}
where situation = 'all'
group by season, player_id
