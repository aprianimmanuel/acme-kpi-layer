-- "Same number on two dashboards": the executive weekly and the marketing daily
-- report must agree wherever their grains overlap. Both read metric_registry, so a
-- definition change moves both; this test fails if either report ever drifts.
--   active_customers_30d   weekly value (as of Sunday) = daily value on that Sunday
--   net_revenue, completed_orders   weekly value = sum of the week's seven daily values
--   average_order_value    weekly value = the week's daily revenue / daily orders
--   coverage               every week has its seven days in the daily report
with weekly as (
    select * from {{ ref('rpt_executive_weekly') }}
),

daily as (
    select * from {{ ref('rpt_marketing_daily') }}
),

daily_by_week as (
    select
        w.week_start,
        count(d.report_date)                 as n_days,
        sum(d.net_revenue)                   as net_revenue,
        sum(d.completed_orders)              as completed_orders,
        sum(d.net_revenue) / nullif(sum(d.completed_orders), 0) as average_order_value
    from weekly as w
    left join daily as d on d.report_date between w.week_start and w.week_end
    group by w.week_start
)

select 'active_customers_30d' as metric_id, cast(w.week_end as varchar) as at, w.active_customers_30d as weekly, d.active_customers_30d as daily
from weekly as w
left join daily as d on d.report_date = w.week_end
where w.active_customers_30d is distinct from d.active_customers_30d

union all

select 'net_revenue', cast(w.week_start as varchar), w.net_revenue, x.net_revenue
from weekly as w join daily_by_week as x using (week_start)
where round(w.net_revenue, 2) is distinct from round(x.net_revenue, 2)

union all

select 'completed_orders', cast(w.week_start as varchar), w.completed_orders, x.completed_orders
from weekly as w join daily_by_week as x using (week_start)
where w.completed_orders is distinct from x.completed_orders

union all

select 'average_order_value', cast(w.week_start as varchar), w.average_order_value, x.average_order_value
from weekly as w join daily_by_week as x using (week_start)
where abs(w.average_order_value - x.average_order_value) > 1e-9
   or (w.average_order_value is null) <> (x.average_order_value is null)

union all

select 'days_in_week', cast(w.week_start as varchar), 7, x.n_days
from weekly as w join daily_by_week as x using (week_start)
where w.is_complete_week and x.n_days <> 7
