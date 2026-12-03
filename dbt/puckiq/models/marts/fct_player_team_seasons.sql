-- Games per player per team per season and game type: a traded player has one row per team.
select
    player_id,
    season,
    game_type,
    team_id,
    any_value(team)                                                         as team,
    count(*)                                                                as games,
    min(game_date)                                                          as first_game_date,
    max(game_date)                                                          as last_game_date,
    string_agg(distinct cast(sweater_number as varchar), ',' order by cast(sweater_number as varchar)) as sweater_numbers
from {{ ref('int_player_games') }}
group by player_id, season, game_type, team_id
