-- The NHL stats API's team season totals (regular season), one row per team. Power play and penalty kill arrive as
-- fractions (0.215); a value above 1 is read as a percentage and divided by 100, so both spellings give a fraction.
select
    season,
    team,
    team_name,
    games_played,
    wins,
    losses,
    ot_losses,
    points,
    goals_for,
    goals_against,
    goals_for_per_game,
    goals_against_per_game,
    case when power_play_pct > 1 then power_play_pct / 100.0 else power_play_pct end as power_play_pct,
    case when penalty_kill_pct > 1 then penalty_kill_pct / 100.0 else penalty_kill_pct end as penalty_kill_pct
from {{ source('raw', 'nhl_team_summary') }}
where team is not null
