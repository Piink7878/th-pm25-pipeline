{{ config(severity='error') }}

-- Gate: more than 10% of non-mobile stations without a province would hide data from the mart.
select unmapped, total, share
from (
    select
        count(*) filter (where province is null) as unmapped,
        count(*) as total,
        count(*) filter (where province is null)::numeric / nullif(count(*), 0) as share
    from {{ ref('dim_station') }}
    where not is_mobile
) as shares
where share > 0.10
