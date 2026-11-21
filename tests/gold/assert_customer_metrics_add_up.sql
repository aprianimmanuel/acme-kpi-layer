-- The customer metrics in metric_registry agree with the dim_customer rows they count,
-- and with each other across dimensions. One row per disagreement:
--   rfm_segments        the segment rows add up to the 'all' row, which is the number
--                       of buyers in dim_customer
--   repeat_purchase_rate rate x buyers per channel adds up to rate x buyers overall
--                       (repeat buyers, whole numbers)
--   retention_dN        a cohort has a row exactly when it has an observed member, and
--                       rate x observed members is the number of retained members
with r as (
    select * from {{ ref('metric_registry') }}
),

c as (
    select * from {{ ref('dim_customer') }}
),

buyers as (
    select count(*) as n from c where is_buyer
),

rfm as (
    select
        sum(value) filter (where dimension = 'rfm_segment') as sum_of_segments,
        max(value) filter (where dimension = 'all')         as all_buyers
    from r
    where metric_id = 'rfm_segments'
),

channel_buyers as (
    select signup_channel, count(*) as n from c where is_buyer group by signup_channel
),

repeat_check as (
    select
        round(sum(rr.value * cb.n))                                         as repeaters_by_channel,
        round(max(ra.value) * max(b.n))                                     as repeaters_overall,
        count(*) filter (where cb.signup_channel is null)                   as channels_without_buyers
    from r as rr
    left join channel_buyers as cb on cb.signup_channel = rr.dimension_value
    cross join buyers as b
    cross join (select value from r where metric_id = 'repeat_purchase_rate' and dimension = 'all') as ra
    where rr.metric_id = 'repeat_purchase_rate' and rr.dimension = 'signup_channel'
),

cohorts as (
    {% for n in [30, 60, 90] %}
    select
        'retention_{{ n }}d'                                   as metric_id,
        signup_cohort_month                                   as cohort_month,
        count(*) filter (where is_observed_{{ n }}d)          as observed,
        count(*) filter (where is_retained_{{ n }}d)          as retained
    from c
    where is_new_member
    group by signup_cohort_month
    having count(*) filter (where is_observed_{{ n }}d) > 0
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),

retention_check as (
    select
        coalesce(k.metric_id, x.metric_id)                    as metric_id,
        coalesce(k.cohort_month, x.period_start)              as cohort_month,
        k.observed,
        k.retained,
        x.value
    from cohorts as k
    full outer join (
        select metric_id, period_start, value from r where grain = 'cohort_month'
    ) as x
        on x.metric_id = k.metric_id and x.period_start = k.cohort_month
)

select 'rfm_segments_do_not_add_up' as issue, null as at, sum_of_segments as expected, all_buyers as actual
from rfm
where sum_of_segments is distinct from all_buyers

union all

select 'rfm_all_is_not_the_buyers', null, b.n, f.all_buyers
from rfm as f, buyers as b
where f.all_buyers is distinct from b.n

union all

select 'repeat_rate_channels_do_not_add_up', null, repeaters_overall, repeaters_by_channel
from repeat_check
where repeaters_by_channel is distinct from repeaters_overall or channels_without_buyers > 0

union all

select 'retention_row_without_observed_members_or_missing', metric_id || ' ' || cohort_month, observed, value
from retention_check
where observed is null or value is null

union all

select 'retention_rate_is_not_retained_over_observed', metric_id || ' ' || cohort_month, retained, round(value * observed)
from retention_check
where round(value * observed) <> retained
