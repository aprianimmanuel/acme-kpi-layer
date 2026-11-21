-- RFM segment sizes: one row per segment, with all buyers alongside and the as-of day.
-- Reads metric_registry only and does no arithmetic: every number is a registry row.
-- Customer-level segments (for audience lists) are in dim_customer.
with registry as (
    select * from {{ ref('metric_registry') }}
    where metric_id = 'rfm_segments' and grain = 'all_time'
),

segments as (
    select dimension_value as rfm_segment, value as customers, period_end as as_of_date
    from registry
    where dimension = 'rfm_segment'
),

total as (
    select value as buyers
    from registry
    where dimension = 'all'
)

select
    s.rfm_segment,
    s.customers,
    t.buyers,
    s.as_of_date
from segments as s
cross join total as t
