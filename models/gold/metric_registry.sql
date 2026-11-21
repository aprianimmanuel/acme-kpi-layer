{#
  metric_registry: every published gold number, and the ONE place where period and
  cohort logic lives.

  Long format, one row per (metric_id, grain, period, dimension value). Every report
  model reads its numbers from here and does no arithmetic of its own, so a definition
  changed below moves every dashboard at once. Formulas are written first in
  seeds/kpi_dictionary.csv; this model implements them:

    net_revenue           sum(gross_amount) of sales            day/week/month/all_time, all + partner_id
    completed_orders      count of sales                        same grains
    average_order_value   net_revenue / completed_orders        same grains (ratio of sums)
    active_customers_30d  distinct canonical customers with a   rolling_30d: one row per day,
                          sale dated d-29 .. d (guests out)     window ending on that day
    retention_30d/60d/90d retained / observed new members       cohort_month (signup month), all
    repeat_purchase_rate  repeat buyers / buyers                all_time, all + signup_channel
    rfm_segments          buyers per RFM segment                all_time, rfm_segment + all

  The order metrics read kpi_base_orders (D01 re-sends, D04 non-positive completed
  amounts and D10 test accounts are already out; D03 guest orders are in with
  customer_id null; customer_id is canonical, D06). A sale is macro is_sale().
  The customer metrics count the flags of dim_customer, which holds the customer-level
  rules (who is a new member, observed, retained, a buyer, in which RFM segment).
  Window: var history_start_date .. var as_of_date.
#}

{%- set grains = var('registry_grains') -%}
{%- set dimensions = var('registry_dimensions') -%}
{%- set history_start = "date '" ~ var('history_start_date') ~ "'" -%}
{%- set as_of = "date '" ~ var('as_of_date') ~ "'" -%}
{%- set active_window_days = 30 -%}
{%- set retention_days = [30, 60, 90] -%}

{%- set period_bounds = {
    'day':      ('order_date', 'order_date'),
    'week':     ("cast(date_trunc('week', order_date) as date)", "cast(date_trunc('week', order_date) as date) + 6"),
    'month':    ("cast(date_trunc('month', order_date) as date)", 'last_day(order_date)'),
    'all_time': (history_start, as_of),
} -%}

with orders as (
    select *
    from {{ ref('kpi_base_orders') }}
    where order_date between {{ history_start }} and {{ as_of }}
),

-- ============================================================ metric definitions
-- What counts as a sale: macro is_sale() (macros/is_sale.sql), the one definition
-- shared with dim_customer. Used by net_revenue, completed_orders, average_order_value
-- and active_customers_30d. Completed orders only: refunded and cancelled orders are
-- excluded (status is the final state), not subtracted. Guest orders count as sales.
sales_flagged as (
    select
        order_id,
        order_date,
        partner_id,
        customer_id,
        gross_amount,
        {{ is_sale('status') }} as is_sale
    from orders
),

order_measures as (
    select
        order_date,
        partner_id,
        -- net_revenue: the amount of every sale
        case when is_sale then gross_amount else 0 end as net_revenue_amount,
        -- completed_orders: one per sale
        case when is_sale then 1 else 0 end            as sale_count,
        -- active_customers_30d: the canonical customer of a sale; null for guests
        case when is_sale then customer_id end         as active_customer_id
    from sales_flagged
),
-- ============================================================ end of definitions

{% if grains | length > 0 %}
order_periods as (
    {%- for g in grains %}
    select
        '{{ g }}'                          as grain,
        {{ period_bounds[g][0] }}          as period_start,
        {{ period_bounds[g][1] }}          as period_end,
        partner_id,
        net_revenue_amount,
        sale_count
    from order_measures
    {%- if not loop.last %}
    union all
    {%- endif %}
    {%- endfor %}
),

order_totals as (
    select
        grain, period_start, period_end,
        'all'                              as dimension,
        'all'                              as dimension_value,
        sum(net_revenue_amount)            as net_revenue,
        sum(sale_count)                    as completed_orders
    from order_periods
    group by grain, period_start, period_end
    {%- for d in dimensions %}

    union all

    select
        grain, period_start, period_end,
        '{{ d }}'                          as dimension,
        cast({{ d }} as varchar)           as dimension_value,
        sum(net_revenue_amount)            as net_revenue,
        sum(sale_count)                    as completed_orders
    from order_periods
    group by grain, period_start, period_end, {{ d }}
    {%- endfor %}
),

order_metrics as (
    select 'net_revenue' as metric_id, grain, period_start, period_end, dimension, dimension_value,
           cast(net_revenue as double) as value
    from order_totals

    union all

    select 'completed_orders', grain, period_start, period_end, dimension, dimension_value,
           cast(completed_orders as double)
    from order_totals

    union all

    -- average_order_value: ratio of the period's sums; undefined without a sale
    select 'average_order_value', grain, period_start, period_end, dimension, dimension_value,
           cast(net_revenue as double) / completed_orders
    from order_totals
    where completed_orders > 0
),
{% else %}
order_metrics as (
    select
        cast(null as varchar) as metric_id, cast(null as varchar) as grain,
        cast(null as date) as period_start, cast(null as date) as period_end,
        cast(null as varchar) as dimension, cast(null as varchar) as dimension_value,
        cast(null as double) as value
    where false
),
{% endif %}

-- Every day whose full 30-day window lies inside the history.
as_of_days as (
    select cast(d as date) as as_of_day
    from generate_series(
        {{ history_start }} + {{ active_window_days - 1 }},
        {{ as_of }},
        interval 1 day
    ) as t(d)
),

active_customer_metrics as (
    select
        'active_customers_30d'                               as metric_id,
        'rolling_30d'                                        as grain,
        d.as_of_day - {{ active_window_days - 1 }}           as period_start,
        d.as_of_day                                          as period_end,
        'all'                                                as dimension,
        'all'                                                as dimension_value,
        cast(count(distinct m.active_customer_id) as double) as value
    from as_of_days as d
    left join order_measures as m
        on  m.active_customer_id is not null
        and m.order_date between d.as_of_day - {{ active_window_days - 1 }} and d.as_of_day
    group by d.as_of_day
),

-- ============================================================ customer KPIs
-- dim_customer holds the customer-level rules (new member, observed, retained, buyer,
-- repeat buyer, RFM segment). Here they are only counted. Each block groups by a
-- column (never by nothing), so no customers means no row.
customers as (
    select * from {{ ref('dim_customer') }}
),

-- retention_30d/60d/90d: retained / observed new members per signup cohort month;
-- no row for a cohort without an observed member. Not fully observed: incomplete.
retention_metrics as (
    {%- for n in retention_days %}
    select
        'retention_{{ n }}d'                                          as metric_id,
        'cohort_month'                                               as grain,
        signup_cohort_month                                          as period_start,
        last_day(signup_cohort_month)                                as period_end,
        'all'                                                        as dimension,
        'all'                                                        as dimension_value,
        cast(count(*) filter (where is_retained_{{ n }}d) as double)
            / count(*) filter (where is_observed_{{ n }}d)            as value,
        count(*) filter (where is_observed_{{ n }}d) = count(*)      as is_fully_observed
    from customers
    where is_new_member
    group by signup_cohort_month
    having count(*) filter (where is_observed_{{ n }}d) > 0
    {%- if not loop.last %}

    union all
    {% endif %}
    {%- endfor %}
),

-- repeat_purchase_rate: repeat buyers / buyers, whole window; overall and by channel
repeat_metrics as (
    select
        'repeat_purchase_rate'                                       as metric_id,
        'all_time'                                                   as grain,
        {{ history_start }}                                          as period_start,
        {{ as_of }}                                                  as period_end,
        'all'                                                        as dimension,
        'all'                                                        as dimension_value,
        cast(count(*) filter (where is_repeat_buyer) as double) / count(*) as value,
        true                                                         as is_fully_observed
    from customers
    where is_buyer
    group by is_buyer

    union all

    select
        'repeat_purchase_rate', 'all_time', {{ history_start }}, {{ as_of }},
        'signup_channel', signup_channel,
        cast(count(*) filter (where is_repeat_buyer) as double) / count(*),
        true
    from customers
    where is_buyer
    group by signup_channel
),

-- rfm_segments: buyers per segment, and all buyers
rfm_metrics as (
    select
        'rfm_segments'                                               as metric_id,
        'all_time'                                                   as grain,
        {{ history_start }}                                          as period_start,
        {{ as_of }}                                                  as period_end,
        'rfm_segment'                                                as dimension,
        rfm_segment                                                  as dimension_value,
        cast(count(*) as double)                                     as value,
        true                                                         as is_fully_observed
    from customers
    where is_buyer
    group by rfm_segment

    union all

    select
        'rfm_segments', 'all_time', {{ history_start }}, {{ as_of }},
        'all', 'all',
        cast(count(*) as double),
        true
    from customers
    where is_buyer
    group by is_buyer
),

all_metrics as (
    select *, true as is_fully_observed from order_metrics
    union all
    select *, true as is_fully_observed from active_customer_metrics
    union all
    select * from retention_metrics
    union all
    select * from repeat_metrics
    union all
    select * from rfm_metrics
)

select
    metric_id || '|' || grain || '|' || cast(period_start as varchar)
        || '|' || dimension || '|' || dimension_value                  as registry_key,
    metric_id,
    grain,
    period_start,
    period_end,
    dimension,
    dimension_value,
    value,
    period_start >= {{ history_start }} and period_end <= {{ as_of }}
        and is_fully_observed                                          as is_complete_period
from all_metrics
