-- One row per NHL player id. Name, position and team come from the player's most recent game,
-- so a corrected spelling or a position change replaces the old one; name_variants counts spellings seen.
-- name_is_ambiguous: another player has the same normalized name (two Sebastian Ahos), so a name alone can't
-- identify the player.
with latest as (
    select *,
           row_number() over (partition by player_id order by game_date desc, game_id desc) as recency
    from {{ ref('int_player_games') }}
),

career as (
    select
        player_id,
        count(*)                                            as games,
        count(distinct season)                              as seasons,
        count(distinct team_id)                             as teams,
        count(distinct first_name || ' ' || last_name)      as name_variants,
        min(game_date)                                      as first_game_date,
        max(game_date)                                      as last_game_date
    from {{ ref('int_player_games') }}
    group by player_id
),

named as (
    select
        l.player_id,
        l.first_name,
        l.last_name,
        l.first_name || ' ' || l.last_name                              as full_name,
        {{ normalize_name("l.first_name || ' ' || l.last_name") }}      as name_normalized,
        l.position_code,
        case l.position_code when 'G' then 'G' when 'D' then 'D' else 'F' end as position_group,
        l.team                                                          as latest_team,
        c.games,
        c.seasons,
        c.teams,
        c.name_variants,
        c.first_game_date,
        c.last_game_date
    from latest l
    join career c using (player_id)
    where l.recency = 1
)

select
    *,
    count(*) over (partition by name_normalized) > 1                as name_is_ambiguous
from named
