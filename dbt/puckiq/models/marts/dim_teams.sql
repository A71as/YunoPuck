-- Teams: abbreviation and canonical name (seeded from the app's teams.py registry).
select
    abbrev,
    canonical_name,
    is_active
from {{ ref('teams') }}
