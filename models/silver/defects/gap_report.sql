-- D09: runs of consecutive days on which a device sent no events at all, between
-- the first and last day of event data. One row per gap. Built on corrected UTC
-- event dates (D07 fixed first, so shifted events do not fill or open gaps).
with daily as (
    select device, event_date, count(*) as n_events
    from {{ ref('stg_events') }}
    where event_date is not null
    group by device, event_date
),

bounds as (
    select min(event_date) as first_date, max(event_date) as last_date from daily
),

calendar as (
    select cast(unnest(generate_series(
        cast(first_date as timestamp), cast(last_date as timestamp), interval 1 day
    )) as date) as event_date
    from bounds
),

grid as (
    select d.device, c.event_date, coalesce(x.n_events, 0) as n_events
    from (select distinct device from daily) as d
    cross join calendar as c
    left join daily as x on x.device = d.device and x.event_date = c.event_date
),

empty_days as (
    select
        device,
        event_date,
        -- consecutive empty days share the same anchor date
        event_date - cast(row_number() over (partition by device order by event_date) as integer)
            as run_anchor
    from grid
    where n_events = 0
)

select
    device,
    min(event_date)                                     as gap_start_date,
    max(event_date)                                     as gap_end_date,
    count(*)                                            as gap_days,
    device || '|' || strftime(min(event_date), '%Y-%m-%d')
           || '|' || strftime(max(event_date), '%Y-%m-%d') as gap_key
from empty_days
group by device, run_anchor
