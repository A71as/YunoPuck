-- Roster spots with the game's season and date and the player's team abbreviation for that game.
select
    r.game_id,
    r.player_id,
    r.team_id,
    case when r.team_id = g.home_team_id then g.home_abbrev else g.away_abbrev end as team,
    r.first_name,
    r.last_name,
    r.sweater_number,
    r.position_code,
    g.season,
    g.game_type,
    g.game_date
from {{ ref('stg_roster_spots') }} as r
inner join {{ ref('stg_games') }} as g using (game_id)
