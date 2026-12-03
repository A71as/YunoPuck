-- Goals in the play-by-play must add up to each team's final score.
-- A shootout adds exactly one goal to the winner's final score, and shootout
-- attempts themselves are not counted.
with pbp_goals as (
    select
        p.game_id,
        count(*) filter (where p.event_team_id = g.home_team_id) as home_goals,
        count(*) filter (where p.event_team_id = g.away_team_id) as away_goals
    from {{ ref('stg_plays') }} as p
    inner join {{ ref('stg_games') }} as g using (game_id)
    where p.event_type = 'goal' and p.period_type <> 'SO'
    group by p.game_id
)

select
    g.game_id,
    g.home_score,
    g.away_score,
    coalesce(b.home_goals, 0) as home_goals,
    coalesce(b.away_goals, 0) as away_goals
from {{ ref('stg_games') }} as g
left join pbp_goals as b using (game_id)
where
    coalesce(b.home_goals, 0) + case when g.last_period_type = 'SO' and g.home_score > g.away_score then 1 else 0 end
    <> g.home_score
    or coalesce(b.away_goals, 0) + case when g.last_period_type = 'SO' and g.away_score > g.home_score then 1 else 0 end
    <> g.away_score
