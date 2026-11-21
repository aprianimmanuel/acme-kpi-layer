-- Executive weekly view: one row per ISO week (Mon-Sun), overall figures.
-- Reads metric_registry only and does no arithmetic: every number is a registry row.
-- active_customers_30d is the registry's rolling value as of the week's last day.
with registry as (
    select * from {{ ref('metric_registry') }}
    where dimension = 'all'
),

weeks as (
    select
        period_start                                                    as week_start,
        period_end                                                      as week_end,
        is_complete_period                                              as is_complete_week,
        max(case when metric_id = 'net_revenue'         then value end) as net_revenue,
        max(case when metric_id = 'completed_orders'    then value end) as completed_orders,
        max(case when metric_id = 'average_order_value' then value end) as average_order_value
    from registry
    where grain = 'week'
    group by period_start, period_end, is_complete_period
),

active as (
    select period_end as as_of_day, value as active_customers_30d
    from registry
    where metric_id = 'active_customers_30d' and grain = 'rolling_30d'
)

select
    w.week_start,
    w.week_end,
    w.is_complete_week,
    w.net_revenue,
    w.completed_orders,
    w.average_order_value,
    a.active_customers_30d
from weeks as w
left join active as a on a.as_of_day = w.week_end
