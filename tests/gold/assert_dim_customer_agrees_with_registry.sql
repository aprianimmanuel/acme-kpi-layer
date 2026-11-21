-- dim_customer and metric_registry count the same sales (both use macro is_sale()
-- and the same window): over the whole history, the customers' completed orders and
-- revenue plus the guest sales (D03, no customer) equal the registry's all_time
-- completed_orders and net_revenue. One row per disagreement.
{% set history_start = "date '" ~ var('history_start_date') ~ "'" %}
{% set as_of = "date '" ~ var('as_of_date') ~ "'" %}
with customers as (
    select sum(completed_orders) as n, sum(net_revenue) as revenue
    from {{ ref('dim_customer') }}
),

guests as (
    select count(*) as n, coalesce(sum(gross_amount), 0) as revenue
    from {{ ref('kpi_base_orders') }}
    where customer_id is null
      and {{ is_sale('status') }}
      and order_date between {{ history_start }} and {{ as_of }}
),

registry as (
    select
        max(case when metric_id = 'completed_orders' then value end) as n,
        max(case when metric_id = 'net_revenue' then value end)      as revenue
    from {{ ref('metric_registry') }}
    where grain = 'all_time' and dimension = 'all'
)

select 'completed_orders' as metric_id, c.n + g.n as customers_plus_guests, r.n as registry
from customers as c, guests as g, registry as r
where c.n + g.n is distinct from r.n

union all

select 'net_revenue', round(c.revenue + g.revenue, 2), round(r.revenue, 2)
from customers as c, guests as g, registry as r
where round(c.revenue + g.revenue, 2) is distinct from round(r.revenue, 2)
