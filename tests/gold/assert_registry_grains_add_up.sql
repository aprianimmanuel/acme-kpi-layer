-- The additive metrics (net_revenue, completed_orders) agree across grains and
-- dimensions: the days of a week/month/all_time sum to that period, and the partners
-- sum to 'all'. Also every day of the window has a daily row and, from
-- history_start_date + 29, a rolling_30d row. One row per disagreement.
{% set history_start = "date '" ~ var('history_start_date') ~ "'" %}
{% set as_of = "date '" ~ var('as_of_date') ~ "'" %}
with r as (
    select * from {{ ref('metric_registry') }}
    where metric_id in ('net_revenue', 'completed_orders')
),

days as (
    select * from r where grain = 'day'
),

coarser as (
    select * from r where grain in ('week', 'month', 'all_time')
),

rolled as (
    select c.registry_key, c.value as period_value, sum(d.value) as sum_of_days
    from coarser as c
    left join days as d
        on  d.metric_id = c.metric_id
        and d.dimension = c.dimension
        and d.dimension_value = c.dimension_value
        and d.period_start between c.period_start and c.period_end
    group by c.registry_key, c.value
),

by_partner as (
    select a.registry_key, a.value as all_value, sum(p.value) as sum_of_partners
    from r as a
    left join r as p
        on  p.metric_id = a.metric_id
        and p.grain = a.grain
        and p.period_start = a.period_start
        and p.dimension = 'partner_id'
    where a.dimension = 'all'
    group by a.registry_key, a.value
),

calendar as (
    select cast(d as date) as day
    from generate_series({{ history_start }}, {{ as_of }}, interval 1 day) as t(d)
)

select 'days_do_not_add_up' as issue, registry_key, period_value as expected, sum_of_days as actual
from rolled
where round(period_value, 2) is distinct from round(sum_of_days, 2)

union all

select 'partners_do_not_add_up', registry_key, all_value, sum_of_partners
from by_partner
where round(all_value, 2) is distinct from round(sum_of_partners, 2)

union all

select 'missing_daily_row', cast(c.day as varchar), null, null
from calendar as c
where not exists (
    select 1 from {{ ref('metric_registry') }} as m
    where m.metric_id = 'net_revenue' and m.grain = 'day' and m.dimension = 'all' and m.period_start = c.day
)

union all

select 'missing_rolling_30d_row', cast(c.day as varchar), null, null
from calendar as c
where c.day >= {{ history_start }} + 29
  and not exists (
    select 1 from {{ ref('metric_registry') }} as m
    where m.metric_id = 'active_customers_30d' and m.grain = 'rolling_30d' and m.period_end = c.day
)
