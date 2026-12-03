{#- A player name as a join key for sources that identify players by name:
    lower case, accents removed (including ø, ł, ß, æ, which strip_accents leaves alone),
    periods and apostrophes dropped (J.T. -> jt, O'Reilly -> oreilly), any other non-letter
    (hyphens, spaces) collapsed to one space. Nicknames (Max vs Maxwell) are not resolved:
    identity is the NHL player id; this key is only for name-keyed joins. -#}
{% macro normalize_name(expr) -%}
trim(regexp_replace(regexp_replace(
    replace(replace(replace(replace(replace(replace(replace(
        strip_accents(lower({{ expr }})),
        'ø', 'o'), 'ł', 'l'), 'ß', 'ss'), 'æ', 'ae'), 'œ', 'oe'), 'đ', 'd'), 'þ', 'th'),
    '[.''’]', '', 'g'),
    '[^a-z]+', ' ', 'g'))
{%- endmacro %}
