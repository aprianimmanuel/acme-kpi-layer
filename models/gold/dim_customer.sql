{#
  dim_customer: one row per real customer (kpi_base_customers: canonical account, test
  accounts out) with the customer-level definitions of the gold batch 2 KPIs, as of
  var as_of_date. metric_registry turns these flags into retention_30d/60d/90d,
  repeat_purchase_rate and rfm_segments by counting them; no other model recomputes
  them. Also the base for audience lists (segment, scores, buyer flags).
  Formulas: seeds/kpi_dictionary.csv.

    retention     new member  = signup_ts in [history_start_date 00:00, window end)
                  observed dN = new member and signup_ts + N days <= window end
                  retained dN = observed and a sale with order_ts - signup_ts in
                                (N-30, N] days (timestamp difference); null if unobserved
    repeat        buyer = >= 1 sale in the window; repeat buyer = >= 2
    RFM           buyers only: row_number() ranks with customer_id as tie-break,
                  score = ceil(5 * rank / n) in integers; segment from R and F,
                  first matching rule wins

  window end = as_of_date + 1 day, 00:00 UTC. A sale = macro is_sale() on
  kpi_base_orders (D01, D04 and D10 already out; customer_id is canonical, D06;
  guest orders, D03, have no customer and count for no one). The cohort month is
  kpi_base_customers.signup_cohort_month: the UTC month of the D07-corrected signup_ts.
#}

{%- set history_start = "date '" ~ var('history_start_date') ~ "'" -%}
{%- set as_of = "date '" ~ var('as_of_date') ~ "'" -%}
{%- set window_end = "(cast(" ~ as_of ~ " as timestamp) + interval 1 day)" -%}
{%- set retention_days = [30, 60, 90] -%}

with customers as (
    select customer_id, signup_ts, signup_cohort_month, signup_channel
    from {{ ref('kpi_base_customers') }}
),

-- ============================================================ customer definitions
-- Sales in the reporting window, under the canonical customer.
sales as (
    select customer_id, order_ts, gross_amount
    from {{ ref('kpi_base_orders') }}
    where {{ is_sale('status') }}
      and customer_id is not null
      and order_date between {{ history_start }} and {{ as_of }}
),

purchases as (
    select
        customer_id,
        count(*)            as completed_orders,
        sum(gross_amount)   as net_revenue,
        max(order_ts)       as last_order_ts
    from sales
    group by customer_id
),

-- retention: new members (signed up inside the window); everyone older is an
-- existing member and is never in a cohort.
members as (
    select
        customer_id,
        signup_ts,
        signup_ts >= cast({{ history_start }} as timestamp)
            and signup_ts < {{ window_end }}                       as is_new_member
    from customers
),

retention as (
    select
        m.customer_id,
        m.is_new_member
        {%- for n in retention_days %},
        -- observed for {{ n }} days: the whole (signup, signup + {{ n }} days] lies in the window
        m.is_new_member
            and m.signup_ts + to_days({{ n }}) <= {{ window_end }}  as is_observed_{{ n }}d,
        -- a sale aged ({{ n - 30 }}, {{ n }}] days after sign-up
        count(s.order_ts) filter (
            where s.order_ts >  m.signup_ts + to_days({{ n - 30 }})
              and s.order_ts <= m.signup_ts + to_days({{ n }})
        ) > 0                                                       as has_sale_{{ n }}d
        {%- endfor %}
    from members as m
    left join sales as s on s.customer_id = m.customer_id
    group by m.customer_id, m.signup_ts, m.is_new_member
),

-- RFM: rank buyers 1..n, ties broken by customer_id.
rfm_ranks as (
    select
        customer_id,
        last_order_ts,
        count(*) over ()                                                  as n_buyers,
        row_number() over (order by last_order_ts, customer_id)           as r_rank,
        row_number() over (order by completed_orders, customer_id)        as f_rank,
        row_number() over (order by net_revenue, customer_id)             as m_rank
    from purchases
),

rfm_scores as (
    select
        customer_id,
        date_diff('microsecond', last_order_ts, {{ window_end }}) / 86400e6   as recency_days,
        -- ceil(5 * rank / n) in integer arithmetic: 1..5
        cast((5 * r_rank + n_buyers - 1) // n_buyers as integer)              as r_score,
        cast((5 * f_rank + n_buyers - 1) // n_buyers as integer)              as f_score,
        cast((5 * m_rank + n_buyers - 1) // n_buyers as integer)              as m_score
    from rfm_ranks
),

rfm_segments as (
    select
        *,
        -- first matching rule wins; M is not used
        case
            when r_score >= 4 and f_score >= 4 then 'champions'
            when r_score <= 2 and f_score >= 3 then 'at_risk'
            when f_score >= 4                  then 'loyal'
            when r_score >= 4 and f_score <= 2 then 'new_or_occasional'
            when r_score <= 2 and f_score <= 2 then 'hibernating'
            else 'needs_attention'
        end                                                                   as rfm_segment
    from rfm_scores
)
-- ============================================================ end of definitions

select
    c.customer_id,
    c.signup_ts,
    c.signup_cohort_month,
    c.signup_channel,
    r.is_new_member,
    {%- for n in retention_days %}
    r.is_observed_{{ n }}d,
    case when r.is_observed_{{ n }}d then r.has_sale_{{ n }}d end    as is_retained_{{ n }}d,
    {%- endfor %}
    coalesce(p.completed_orders, 0)                                 as completed_orders,
    coalesce(p.net_revenue, 0)                                      as net_revenue,
    p.last_order_ts,
    coalesce(p.completed_orders, 0) >= 1                            as is_buyer,
    coalesce(p.completed_orders, 0) >= 2                            as is_repeat_buyer,
    s.recency_days,
    s.r_score,
    s.f_score,
    s.m_score,
    s.rfm_segment,
    {{ as_of }}                                                     as as_of_date
from customers as c
inner join retention as r on r.customer_id = c.customer_id
left join purchases as p on p.customer_id = c.customer_id
left join rfm_segments as s on s.customer_id = c.customer_id
