-- Marketing daily view: one row per day, overall figures.
-- Reads metric_registry only and does no arithmetic: every number is a registry row.
-- active_customers_30d is the registry's rolling value as of that day (null before
-- the first full 30-day window).
with registry as (
    select * from {{ ref('metric_registry') }}
    where dimension = 'all'
),

days as (
    select
        period_start                                                    as report_date,
        max(case when metric_id = 'net_revenue'         then value end) as net_revenue,
        max(case when metric_id = 'completed_orders'    then value end) as completed_orders,
        max(case when metric_id = 'average_order_value' then value end) as average_order_value
    from registry
    where grain = 'day'
    group by period_start
),

active as (
    select period_end as as_of_day, value as active_customers_30d
    from registry
    where metric_id = 'active_customers_30d' and grain = 'rolling_30d'
)

select
    d.report_date,
    d.net_revenue,
    d.completed_orders,
    d.average_order_value,
    a.active_customers_30d
from days as d
left join active as a on a.as_of_day = d.report_date
