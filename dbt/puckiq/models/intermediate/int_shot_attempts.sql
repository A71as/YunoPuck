-- Unblocked shot attempts (goal, shot on goal, missed shot) outside shootouts, with the
-- shooting team's perspective: strength state, empty net, rebound, and coordinates
-- normalized so every shot attacks the net at x = +89.
with plays as (
    select
        p.*,
        g.home_team_id,
        g.away_team_id,
        lag(p.event_type) over w        as prev_event_type,
        lag(p.event_team_id) over w     as prev_event_team_id,
        lag(p.period_seconds) over w    as prev_period_seconds,
        lag(p.period) over w            as prev_period
    from {{ ref('stg_plays') }} p
    join {{ ref('stg_games') }} g using (game_id)
    window w as (partition by p.game_id order by p.sort_order)
),

attempts as (
    select
        *,
        event_team_id = home_team_id                                   as is_home,
        try_cast(nullif(substr(situation_code, 1, 1), '') as integer)                  as away_goalie,
        try_cast(nullif(substr(situation_code, 2, 1), '') as integer)                  as away_skaters,
        try_cast(nullif(substr(situation_code, 3, 1), '') as integer)                  as home_skaters,
        try_cast(nullif(substr(situation_code, 4, 1), '') as integer)                  as home_goalie,
        -- which net the shooter attacks: home attacks the side it is not defending
        case
            when home_defending_side is null then sign(x)                       -- older games: assume offensive half
            when (event_team_id = home_team_id) = (home_defending_side = 'left') then 1
            else -1
        end                                                            as attack_sign
    from plays
    where event_type in ('goal', 'shot-on-goal', 'missed-shot')
      and period_type <> 'SO'
      and x is not null and y is not null
)

select
    game_id,
    event_id,
    sort_order,
    period,
    period_seconds,
    event_team_id                                                      as team_id,
    is_home,
    shooter_id,
    goalie_id,
    event_type,
    event_type = 'goal'                                                as is_goal,
    coalesce(shot_type, 'unknown')                                     as shot_type,
    x * attack_sign                                                    as x_norm,
    y * attack_sign                                                    as y_norm,
    sqrt(power(89 - x * attack_sign, 2) + power(y * attack_sign, 2))  as distance,
    degrees(atan2(abs(y), 89 - x * attack_sign))                       as angle,
    case when is_home then home_skaters else away_skaters end          as own_skaters,
    case when is_home then away_skaters else home_skaters end          as opp_skaters,
    -- situationCode is empty in pre-2009-10 data: strength unknown, empty net assumed false
    coalesce(case when is_home then home_skaters else away_skaters end || 'v' ||
             case when is_home then away_skaters else home_skaters end, 'unknown')
                                                                       as strength_state,
    coalesce((case when is_home then away_goalie else home_goalie end) = 0, false)
                                                                       as is_empty_net,
    coalesce(prev_event_type in ('shot-on-goal', 'missed-shot', 'blocked-shot', 'goal')
             and prev_event_team_id = event_team_id
             and prev_period = period
             and period_seconds - prev_period_seconds <= 3, false)    as is_rebound,
    period_seconds - case when prev_period = period then prev_period_seconds end
                                                                       as seconds_since_prev_event,
    prev_event_type
from attempts
