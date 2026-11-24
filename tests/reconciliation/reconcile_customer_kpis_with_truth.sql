-- Gold batch 2 (customer KPIs) vs the generator's truth.json, the parts that must hold
-- exactly without the answer key. The full value-by-value reconciliation, with D03 and
-- D04 restored, is scripts/expected_from_clean.py (make reconcile).
--   retention members   for every cohort and day offset, the members observed in gold
--                       (dim_customer) = truth's members, exactly. Members do not depend
--                       on orders, so this checks the cohort rule, the observation rule,
--                       D07 (corrected signup), D06 (duplicates merged) and D10 (test
--                       accounts out). Same cells on both sides.
--   retention rates     gold <= truth after rounding gold to truth's 4 dp: gold can only
--                       lose retained members (D03 guest orders and D04 orders are not
--                       visible to it), and rounding keeps the order. Not a tolerance.
--   buyers              gold buyers (rfm_segments, 'all') <= truth buyers, for the same
--                       reason; segment names are truth's six.
-- Two-sided: gold must also not be too LOW. A bug that drops buyers or retained members
-- would pass the upper bounds above, so the gap to truth is bounded from below too. The
-- only legitimate gap is the D03/D04 bridge (guest orders and non-positive amounts that
-- gold cannot see), and its size is derived here from the defect manifest:
--   bridge orders     the manifest's D03 and D04 orders, each with its owning customer
--                     (D04: the exported customer_id; D03: the customer on the
--                     order_placed event) and that customer's signup cohort.
--   retained gap      truth retained (rate * members, exact: the rate is a 4 dp rounding
--                     of retained/members and members < 10,000) minus gold retained must
--                     be between 0 and the number of bridge orders of that cohort: each
--                     member lost needs at least one bridge order of their own.
--   buyers gap        truth buyers - gold buyers between 0 and the number of distinct
--                     customers owning bridge orders.
--   repeat buyers     the same bounds, with truth's repeat buyers taken from its 4 dp
--                     rate and buyers: the integer range the rate allows.
-- These are honest bounds, not equality. Exact equality, with D03 and D04 restored one
-- rule at a time, stays the job of scripts/expected_from_clean.py (make reconcile).
-- Per-segment RFM sizes are not bounded here: RFM is rank-based, so a lost buyer shifts
-- other buyers across segment edges (156 of them today); make reconcile covers them.
-- Test-only: reads truth.json. Valid only for the default window: checked first.
{{ config(tags=['reconciliation']) }}

with truth as (
    select
        generator.history_start                       as history_start,
        generator.history_end                         as history_end,
        headline.buyers                               as buyers,
        cast(round(headline.repeat_purchase_rate * 10000) as bigint) as repeat_rate_x10000,
        to_json(retention_by_cohort)                  as retention_json,
        to_json(rfm_segments)                         as segments_json
    from read_json('{{ var("truth_path") }}/truth.json')
),

truth_cells as (
    select
        cast(k || '-01' as date)                                                   as cohort_month,
        d.days,
        cast(json_extract(retention_json, '$."' || k || '".d' || d.days || '.members') as bigint)
                                                                                   as members,
        cast(json_extract(retention_json, '$."' || k || '".d' || d.days || '.rate') as double)
                                                                                   as rate
    from truth, unnest(json_keys(retention_json)) as u(k), (values (30), (60), (90)) as d(days)
),

gold_members as (
    {% for n in [30, 60, 90] %}
    select signup_cohort_month as cohort_month, {{ n }} as days, count(*) as members
    from {{ ref('dim_customer') }}
    where is_observed_{{ n }}d
    group by signup_cohort_month
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),

gold_rates as (
    select period_start as cohort_month, cast(replace(replace(metric_id, 'retention_', ''), 'd', '') as integer) as days, value
    from {{ ref('metric_registry') }}
    where grain = 'cohort_month'
),

cells as (
    select
        coalesce(t.cohort_month, m.cohort_month)    as cohort_month,
        coalesce(t.days, m.days)                    as days,
        t.members                                   as truth_members,
        m.members                                   as gold_members,
        t.rate                                      as truth_rate,
        r.value                                     as gold_rate
    from (select * from truth_cells where members is not null) as t
    full outer join gold_members as m
        on m.cohort_month = t.cohort_month and m.days = t.days
    left join gold_rates as r
        on r.cohort_month = coalesce(t.cohort_month, m.cohort_month)
       and r.days = coalesce(t.days, m.days)
),

-- ------------------------------------------------------------ the D03/D04 bridge
manifest_orders as (
    select distinct key as order_id, defect_id
    from read_csv(
        '{{ var("truth_path") }}/defects_manifest.csv',
        header = true, all_varchar = true
    )
    where defect_id in ('D03', 'D04') and "table" = 'orders'
),

placed_owner as (
    select
        json_extract_string(properties_json, '$.order_id') as order_id,
        min(customer_id)                                   as customer_id
    from {{ source('bronze', 'events') }}
    where event_type = 'order_placed'
    group by 1
),

bridge as (
    select
        m.order_id,
        m.defect_id,
        coalesce(o.customer_id, e.customer_id)             as owner_id,
        d.signup_cohort_month                              as cohort_month
    from manifest_orders as m
    left join {{ ref('stg_orders') }} as o on o.order_id = m.order_id
    left join placed_owner as e on e.order_id = m.order_id
    left join {{ ref('dim_customer') }} as d
        on d.customer_id = coalesce(o.customer_id, e.customer_id)
),

bridge_by_cohort as (
    select cohort_month, count(*) as bridge_orders
    from bridge
    group by cohort_month
),

bridge_totals as (
    select count(distinct owner_id) as bridge_customers from bridge
),

gold_retained as (
    {% for n in [30, 60, 90] %}
    select signup_cohort_month as cohort_month, {{ n }} as days,
           count(*) filter (where is_retained_{{ n }}d) as retained
    from {{ ref('dim_customer') }}
    where is_observed_{{ n }}d
    group by signup_cohort_month
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),

gold_customers as (
    select
        count(*) filter (where is_buyer)           as buyers,
        count(*) filter (where is_repeat_buyer)    as repeat_buyers
    from {{ ref('dim_customer') }}
),

gold_segments as (
    select dimension_value as segment, value
    from {{ ref('metric_registry') }}
    where metric_id = 'rfm_segments' and dimension = 'rfm_segment'
)

select 'window_differs_from_truth' as issue,
       'history ' || t.history_start || '..' || t.history_end as detail,
       null as gold, null as truth
from truth as t
where t.history_start <> date '{{ var("history_start_date") }}'
   or t.history_end <> date '{{ var("as_of_date") }}'

union all

select 'retention_members_differ', cohort_month || ' d' || days, gold_members, truth_members
from cells
where gold_members is distinct from truth_members

union all

select 'retention_rate_above_truth', cohort_month || ' d' || days, round(gold_rate, 4), truth_rate
from cells
where gold_rate is null or round(gold_rate, 4) > truth_rate

union all

select 'buyers_above_truth', 'rfm_segments all', g.value, t.buyers
from truth as t
left join (
    select value from {{ ref('metric_registry') }}
    where metric_id = 'rfm_segments' and dimension = 'all'
) as g on true
where g.value is null or g.value > t.buyers

union all

select 'segment_not_in_truth', s.segment, s.value, null
from gold_segments as s, truth as t
where json_extract(t.segments_json, '$."' || s.segment || '"') is null

union all

-- ------------------------------------------------------------ the lower sides
select 'bridge_order_without_owner', b.order_id, null, null
from bridge as b
where b.cohort_month is null

union all

select 'retained_gap_outside_bridge',
       t.cohort_month || ' d' || t.days
           || ' (bridge orders ' || coalesce(bc.bridge_orders, 0) || ')',
       g.retained,
       cast(round(t.rate * t.members) as bigint)
from (select * from truth_cells where members is not null) as t
left join gold_retained as g on g.cohort_month = t.cohort_month and g.days = t.days
left join bridge_by_cohort as bc on bc.cohort_month = t.cohort_month
where g.retained is null
   or cast(round(t.rate * t.members) as bigint) - g.retained < 0
   or cast(round(t.rate * t.members) as bigint) - g.retained > coalesce(bc.bridge_orders, 0)

union all

select 'buyers_gap_outside_bridge',
       'truth - gold must be 0..' || bt.bridge_customers,
       gc.buyers, t.buyers
from truth as t, gold_customers as gc, bridge_totals as bt
where t.buyers - gc.buyers < 0 or t.buyers - gc.buyers > bt.bridge_customers

union all

select 'repeat_buyers_gap_outside_bridge',
       'truth repeat buyers ' || ((2 * t.repeat_rate_x10000 - 1) * t.buyers + 19999) // 20000
           || '..' || ((2 * t.repeat_rate_x10000 + 1) * t.buyers) // 20000
           || ', bridge customers ' || bt.bridge_customers,
       gc.repeat_buyers, null
from truth as t, gold_customers as gc, bridge_totals as bt
where gc.repeat_buyers > ((2 * t.repeat_rate_x10000 + 1) * t.buyers) // 20000
   or ((2 * t.repeat_rate_x10000 - 1) * t.buyers + 19999) // 20000 - gc.repeat_buyers
          > bt.bridge_customers
