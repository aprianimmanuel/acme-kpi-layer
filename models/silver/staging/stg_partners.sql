-- One row per partner brand. Typed only; no defects target this table.
select
    cast(partner_id as bigint)            as partner_id,
    partner_name,
    category,
    city,
    cast(joined_date as date)             as joined_date,
    cast(earn_rate_pct as decimal(5, 2))  as earn_rate_pct,
    is_active
from {{ ref('brz_partners') }}
