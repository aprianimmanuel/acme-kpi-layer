-- Gold vs the generator's truth.json (computed from the clean data, before defects).
-- truth.json counts the 90 D04 orders at their true amount; gold excludes them, because
-- the export lost that amount (0 or negative). The bridge adds them back from the
-- answer key: manifest D04 order ids, priced from their own order lines (the generator
-- builds every order amount as the sum of its lines). Nothing else differs:
--   gold + D04 bridge = truth, exactly, for revenue, completed orders, AOV and the
--   revenue share by partner category (through the partner_id dimension).
-- Tolerance: var truth_tolerance (relative), after rounding gold to truth's precision
-- (2 dp for money, 4 dp for shares, exact for counts). Test-only: reads the manifest.
-- Valid only for the default window (as_of_date = truth's history_end): checked first.
{{ config(tags=['reconciliation']) }}
{% set tol = var('truth_tolerance') %}

with truth as (
    select
        generator.history_start                         as history_start,
        generator.history_end                           as history_end,
        cast(headline.revenue as decimal(18, 2))        as revenue,
        headline.completed_orders                       as completed_orders,
        cast(headline.aov as decimal(18, 2))            as aov,
        to_json(headline.revenue_share_by_category)     as share_json
    from read_json('{{ var("truth_path") }}/truth.json')
),

truth_share as (
    select k as category, cast(json_extract(share_json, '$."' || k || '"') as double) as share
    from truth, unnest(json_keys(share_json)) as u(k)
),

d04_orders as (
    select o.order_id, o.partner_id, o.status
    from read_csv('{{ var("truth_path") }}/defects_manifest.csv', header = true, all_varchar = true) as m
    inner join {{ ref('stg_orders') }} as o on o.order_id = m.key
    where m.defect_id = 'D04' and m."table" = 'orders'
),

d04_bridge as (
    select
        d.partner_id,
        count(distinct d.order_id)  as n_orders,
        sum(i.line_amount)          as amount
    from d04_orders as d
    inner join {{ ref('stg_order_items') }} as i on i.order_id = d.order_id
    where d.status = 'completed'
    group by d.partner_id
),

gold_partner as (
    select
        cast(dimension_value as bigint)                                       as partner_id,
        max(case when metric_id = 'net_revenue' then value end)               as revenue,
        max(case when metric_id = 'completed_orders' then value end)          as completed_orders
    from {{ ref('metric_registry') }}
    where grain = 'all_time' and dimension = 'partner_id'
    group by dimension_value
),

gold_all as (
    select
        max(case when metric_id = 'net_revenue' then value end)               as revenue,
        max(case when metric_id = 'completed_orders' then value end)          as completed_orders
    from {{ ref('metric_registry') }}
    where grain = 'all_time' and dimension = 'all'
),

bridged as (
    select
        cast(round(g.revenue, 2) as decimal(18, 2)) + b.amount               as revenue,
        cast(g.completed_orders as bigint) + b.n_orders                       as completed_orders,
        b.amount                                                              as bridge_amount,
        b.n_orders                                                            as bridge_orders
    from gold_all as g
    cross join (select sum(amount) as amount, sum(n_orders) as n_orders from d04_bridge) as b
),

bridged_share as (
    select
        p.category,
        sum(cast(round(coalesce(g.revenue, 0), 2) as decimal(18, 2)) + coalesce(b.amount, 0)) as revenue
    from {{ ref('stg_partners') }} as p
    left join gold_partner as g on g.partner_id = p.partner_id
    left join d04_bridge as b on b.partner_id = p.partner_id
    group by p.category
),

checks as (
    select 'net_revenue' as check_name,
           cast(b.revenue as double) as gold_bridged, cast(t.revenue as double) as truth
    from bridged as b, truth as t
    union all
    select 'completed_orders', b.completed_orders, t.completed_orders
    from bridged as b, truth as t
    union all
    select 'average_order_value', round(cast(b.revenue as double) / b.completed_orders, 2), cast(t.aov as double)
    from bridged as b, truth as t
    union all
    select 'revenue_share_' || s.category,
           round(cast(s.revenue as double) / sum(cast(s.revenue as double)) over (), 4), ts.share
    from bridged_share as s
    full outer join truth_share as ts on ts.category = s.category
)

select 'window_differs_from_truth' as issue,
       'history ' || t.history_start || '..' || t.history_end as detail, null as gold_bridged, null as truth
from truth as t
where t.history_start <> date '{{ var("history_start_date") }}'
   or t.history_end <> date '{{ var("as_of_date") }}'

union all

select 'value_differs', check_name, gold_bridged, truth
from checks
where gold_bridged is null or truth is null
   or abs(gold_bridged - truth) > {{ tol }} * abs(truth)
