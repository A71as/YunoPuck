-- One row per finished game with the result and unblocked shot attempts by side.
with attempts as (
    select
        game_id,
        count(*) filter (where is_home)              as home_attempts,
        count(*) filter (where not is_home)          as away_attempts
    from {{ ref('int_shot_attempts') }}
    group by game_id
)

select
    g.game_id,
    g.season,
    g.game_type,
    g.game_date,
    g.home_abbrev,
    g.away_abbrev,
    g.home_score,
    g.away_score,
    case when g.home_score > g.away_score then 'home' else 'away' end   as winner,
    g.last_period_type,
    g.last_period_type <> 'REG'                                          as went_past_regulation,
    g.home_shots_on_goal,
    g.away_shots_on_goal,
    coalesce(a.home_attempts, 0)                                         as home_unblocked_attempts,
    coalesce(a.away_attempts, 0)                                         as away_unblocked_attempts,
    g.venue,
    g.start_time_utc
from {{ ref('stg_games') }} g
left join attempts a using (game_id)
