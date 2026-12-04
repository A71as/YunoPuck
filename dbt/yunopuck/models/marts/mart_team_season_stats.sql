-- One row per team per season for the Tonight page's team view. Record, goals and special teams come from the NHL
-- stats API; xGF% and CF% are five-on-five shares from MoneyPuck (xGF% = xG for / (xG for + xG against), CF% = shot
-- attempts for / (for + against); MoneyPuck's own Corsi % fills in if the attempts columns are missing). A source
-- that is missing for a team leaves its columns null.
with mp as (
    select
        season,
        team,
        games_played,
        case
            when xgoals_for + xgoals_against > 0 then xgoals_for / (xgoals_for + xgoals_against)
        end as xgf_pct_5v5,
        coalesce(
            case
                when shot_attempts_for + shot_attempts_against > 0
                    then shot_attempts_for / (shot_attempts_for + shot_attempts_against)
            end,
            corsi_pct
        ) as cf_pct_5v5
    from {{ ref('stg_mp_teams') }}
    where situation = '5on5'
)

select
    coalesce(n.season, mp.season) as season,
    coalesce(n.team, mp.team) as team,
    coalesce(n.games_played, mp.games_played) as games_played,
    n.wins,
    n.losses,
    n.ot_losses,
    n.points,
    n.goals_for,
    n.goals_against,
    n.goals_for_per_game,
    n.goals_against_per_game,
    mp.xgf_pct_5v5,
    mp.cf_pct_5v5,
    n.power_play_pct,
    n.penalty_kill_pct
from {{ ref('stg_nhl_team_summary') }} as n
full outer join mp on n.season = mp.season and n.team = mp.team
