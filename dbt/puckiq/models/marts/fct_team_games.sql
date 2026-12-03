-- One row per team per game (two per game): the shape rolling team-form features need.
select
    game_id,
    season,
    game_type,
    game_date,
    home_abbrev as team,
    away_abbrev as opponent,
    true as is_home,
    home_score as goals_for,
    away_score as goals_against,
    home_unblocked_attempts as attempts_for,
    away_unblocked_attempts as attempts_against,
    winner = 'home' as won,
    went_past_regulation
from {{ ref('fct_games') }}
union all
select
    game_id,
    season,
    game_type,
    game_date,
    away_abbrev as team,
    home_abbrev as opponent,
    false as is_home,
    away_score as goals_for,
    home_score as goals_against,
    away_unblocked_attempts as attempts_for,
    home_unblocked_attempts as attempts_against,
    winner = 'away' as won,
    went_past_regulation
from {{ ref('fct_games') }}
