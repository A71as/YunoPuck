{#- unique_key is the game, not the event: a corrected game is deleted and reinserted whole,
    so events the NHL removed don't linger. -#}
{{ config(materialized='incremental', unique_key='game_id', incremental_strategy='delete+insert') }}

-- Feature table for the expected-goals model: one row per unblocked shot attempt.
select
    s.*,
    g.season,
    g.game_type,
    g.game_date,
    g.loaded_at as source_loaded_at   -- when the raw file was (re)loaded; the incremental high-water mark
from {{ ref('int_shot_attempts') }} as s
inner join {{ ref('stg_games') }} as g using (game_id)
{% if is_incremental() %}
-- games loaded or reloaded since the last run
    where g.loaded_at > (select coalesce(max(prev.source_loaded_at), timestamp '1900-01-01') from {{ this }} as prev)
{% endif %}
