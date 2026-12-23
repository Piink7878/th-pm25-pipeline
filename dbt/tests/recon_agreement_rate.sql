{{ config(severity='warn') }}

-- Warn: with at least 100 comparable live/history pairs, fewer than 90% agreeing within tolerance.
select agreeing, comparable, share
from (
    select
        count(*) filter (where agrees) as agreeing,
        count(*) as comparable,
        count(*) filter (where agrees)::numeric / nullif(count(*), 0) as share
    from {{ ref('recon_live_vs_history') }}
) as shares
where comparable >= 100 and share < 0.90
