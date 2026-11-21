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
-- Test-only: reads truth.json. Valid only for the default window: checked first.
{{ config(tags=['reconciliation']) }}

with truth as (
    select
        generator.history_start                       as history_start,
        generator.history_end                         as history_end,
        headline.buyers                               as buyers,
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
