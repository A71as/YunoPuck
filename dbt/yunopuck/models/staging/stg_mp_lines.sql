-- MoneyPuck's season lines file (data from MoneyPuck.com): one row per forward line or defense pairing,
-- team and situation. `name` lists the players, e.g. "A - B - C".
select
    season,
    line_id,
    name as line_name,
    team,
    position as line_type,
    situation,
    games_played,
    icetime_seconds
from {{ source('raw', 'moneypuck_lines') }}
